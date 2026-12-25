"""从卡达原皮 GLB 的绑定姿势生成六张等比例正交图。仅在实际渲染时加载 OpenGL。"""
import io
import json
import msvcrt
import shutil
import struct
import tempfile
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from media import check_model, checked_path, require, sha
from project_paths import RUNTIME

SIZE = 2048
VERSION = 1
OVERVIEW = "六视图总览.png"
SHEET = (1800, 1320)
MANIFEST = "清单.json"
# 这些原皮的导出贴图在实体表面也有零透明度。仅为已核对的部件保留 RGB，
# 其他材质（翅膀、刀光、渐隐的龙尾等）仍使用 GLB 声明的透明度。
OPAQUE_PARTS = {
    "10000": {"level1", "Kayle_Base_Body_Mat"},
    "28000": {"Eve_MAT"},
    "429000": {"Spear"},
}
# 名称、相机所在轴、画面向右、画面向上。左右按角色自身，+Z 正面，+Y 向上。
VIEWS = [
    ("正视图", "+Z", (1, 0, 0), (0, 1, 0)),
    ("后视图", "-Z", (-1, 0, 0), (0, 1, 0)),
    ("左视图", "+X", (0, 0, -1), (0, 1, 0)),
    ("右视图", "-X", (0, 0, 1), (0, 1, 0)),
    ("俯视图", "+Y", (1, 0, 0), (0, 0, -1)),
    ("仰视图", "-Y", (1, 0, 0), (0, 0, 1)),
]
FILES = [f"{i:02}_{name}.png" for i, (name, *_) in enumerate(VIEWS, 1)] + [OVERVIEW]


def signature(d):
    model = d["model"]
    visible = sorted(p["name"] for p in model["siteParts"] if p["visible"])
    require(visible, "缺少可见部件")
    result = dict(version=VERSION, skinId=d["skinId"], name=d["name"], title=d["title"],
                sourceSHA256=model["sha256"], visible=visible, pose="bind", projection="orthographic",
                size=SIZE, cameras={name: axis for name, axis, *_ in VIEWS})
    if "formKey" in d:
        result.update(formKey=d["formKey"],siteLabel=d["siteLabel"])
    if d.get("pose"):
        result.update(pose=d["pose"],version=2)
    opaque = OPAQUE_PARTS.get(d["skinId"], set()).intersection(visible)
    if opaque:
        result["opaqueMaterials"] = sorted(opaque)
    return result


def verify(folder, d, *, full=True):
    root = folder / "六视图"
    require(root.resolve() == folder.resolve() / "六视图", "六视图目录越界")
    manifest = json.loads((root / MANIFEST).read_text("utf8"))
    require(all(manifest.get(k) == v for k, v in signature(d).items()), "六视图来源、部件或版本已变化")
    for name in FILES:
        item = manifest["files"][name]
        path = root / name
        if not path.exists():
            raise FileNotFoundError(2, "缺少六视图文件", str(path))
        if full:
            try:
                checked_path(root, item, name)
            except ValueError as exc:
                raise ValueError(f"{name} {exc}") from exc
            with Image.open(path) as image:
                require(image.format == "PNG", f"{name} 格式异常")
                if name == OVERVIEW:
                    require(image.size == SHEET, "总览尺寸异常")
                else:
                    require(image.mode == "RGBA" and image.size == (SIZE, SIZE), f"{name} 规格异常")
                image.verify()
        else:
            require(path.stat().st_size == item["bytes"], f"{name} 大小异常")
    return manifest


def geometry(path, visible, opaque=()):
    """按本站导出布局读取局部顶点和 UV，忽略动画区。拒绝未经处理的节点变换。"""
    import numpy as np

    with path.open("rb") as f:
        length = struct.unpack("<4s4I", f.read(20))[3]
        g = json.loads(f.read(length))
        start = f.tell() + 8
        nodes = [i for i, n in enumerate(g["nodes"]) if "mesh" in n]
        require(len(nodes) == 1 and nodes[0] in g["scenes"][g.get("scene", 0)]["nodes"],
                "仅支持单个根网格")
        node = g["nodes"][nodes[0]]
        require(not set(node).intersection(("translation", "scale", "rotation", "matrix", "weights")),
                "网格存在额外变换")

        def block(i):
            v = g["bufferViews"][i]
            f.seek(start + v.get("byteOffset", 0))
            return f.read(v["byteLength"])

        def array(i, dim):
            a = g["accessors"][i]
            v = g["bufferViews"][a["bufferView"]]
            require(a["type"] == {1: "SCALAR", 2: "VEC2", 3: "VEC3"}[dim]
                    and a["componentType"] == (5125 if dim == 1 else 5126)
                    and "sparse" not in a, "顶点或索引格式已变化")
            return np.ndarray((a["count"], dim), "<u4" if dim == 1 else "<f4",
                              block(a["bufferView"]), a.get("byteOffset", 0),
                              (v.get("byteStride", dim * 4), 4))

        for p in g["meshes"][node["mesh"]]["primitives"]:
            mat = g["materials"][p["material"]]
            if mat["name"] not in visible:
                continue
            require(p.get("mode", 4) == 4 and not p.get("targets"), "需要无形变目标的三角网格")
            attrs = p["attributes"]
            pos = array(attrs["POSITION"], 3)
            uv = array(attrs["TEXCOORD_0"], 2)
            indices = array(p["indices"], 1).reshape(-1, 3)
            require(indices.max() < len(pos) and np.isfinite(pos).all(), "顶点数据异常")
            pbr = mat["pbrMetallicRoughness"]
            image = Image.new("RGBA", (1, 1), "white")
            if "baseColorTexture" in pbr:
                texture = g["textures"][pbr["baseColorTexture"]["index"]]
                data = block(g["images"][texture["source"]]["bufferView"])
                with Image.open(io.BytesIO(data)) as im:
                    image = im.convert("RGBA")
            factor = pbr.get("baseColorFactor", [1, 1, 1, 1])
            tint = tuple(c ** (1/2.2) for c in factor[:3]) + (factor[3],)
            blend = mat.get("alphaMode") == "BLEND" and mat["name"] not in opaque
            yield pos, uv, indices, image, tint, blend


def render(path, visible, opaque=(), *, posed=None):
    import moderngl as gl
    import numpy as np

    ctx = gl.create_standalone_context()
    try:
        program = ctx.program(vertex_shader="""#version 330
            uniform vec3 center;
            uniform mat3 basis;
            in vec3 position;
            in vec2 texcoord;
            out vec2 uv;
            void main() {
                gl_Position = vec4(basis * (position-center), 1.);
                uv = texcoord;
            }""", fragment_shader="""#version 330
            uniform sampler2D albedo;
            uniform vec4 tint;
            uniform bool blend, translucent;
            in vec2 uv;
            out vec4 color;
            void main() {
                color = texture(albedo,uv) * tint;
                if (!blend) color.a = 1.;
                if (color.a <= 0. || (color.a < 0.999) != translucent) discard;
                color.rgb *= color.a;
            }""")
        target = ctx.simple_framebuffer((SIZE, SIZE), components=4, samples=4)
        resolved = ctx.simple_framebuffer((SIZE, SIZE), components=4)
        ctx.enable(gl.DEPTH_TEST | gl.CULL_FACE | gl.BLEND)
        ctx.blend_func = gl.ONE, gl.ONE_MINUS_SRC_ALPHA
        meshes, bounds = [], []
        shapes = geometry(path, visible, opaque) if posed is None else posed
        for pos, uv, idx, im, tint, blend in shapes:
            bounds.extend((pos.min(axis=0), pos.max(axis=0)))
            tex = ctx.texture(im.size, 4, im.tobytes())
            tex.build_mipmaps()
            vertices = ctx.buffer(np.column_stack((pos, uv)).astype("f4").tobytes())
            indices = ctx.buffer(idx.tobytes())
            vao = ctx.vertex_array(program, [(vertices, "3f 2f", "position", "texcoord")], indices)
            centers = pos[idx].mean(axis=1) if blend else None
            meshes.append((vao, tex, tint, blend, centers, idx, indices))
        require(meshes, "无可渲染部件")
        low, high = np.min(bounds, axis=0), np.max(bounds, axis=0)
        program["center"].value = tuple((low + high) / 2)
        span = float(max(high - low))
        require(span > 0, "网格尺寸为零")
        for _, _, right, up in VIEWS:
            eye = np.cross(right, up)
            basis = np.array([right, up, -eye]) * (1.8 / span)
            program["basis"].write(basis.T.astype("f4").tobytes())
            target.use()
            target.depth_mask = True
            target.clear()
            # 先写入不透明表面，再按从远到近的顺序混合半透明三角面。
            for translucent in (False, True):
                program["translucent"].value = translucent
                target.depth_mask = not translucent
                for vao, tex, tint, blend, centers, idx, indices in meshes:
                    if translucent:
                        if not blend:
                            continue
                        indices.write(idx[np.argsort(centers @ eye)].tobytes())
                    program["tint"].value = tint
                    program["blend"].value = blend
                    tex.use()
                    vao.render()
            ctx.copy_framebuffer(resolved, target)
            pixels = resolved.read(components=4)
            yield Image.frombytes("RGBa", (SIZE, SIZE), pixels, "raw", "RGBa", 0, -1).convert("RGBA")
    finally:
        ctx.release()


def overview(d, thumbs):
    sheet = Image.new("RGB", SHEET, "#111925")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype("msyhbd.ttc", 42)
    label = ImageFont.truetype("msyh.ttc", 28)
    small = ImageFont.truetype("msyh.ttc", 22)
    suffix = '   /   '+d["formName"] if "formKey" in d else ''
    draw.text((46, 49), f'{d["name"]}   /   {d["title"]}'+suffix, "#f2f5fa", title, anchor="lm")
    heading=d.get("pose",{}).get("label","原皮  ·  初始姿势")
    draw.text((1754, 50), heading+"    /    正交六视图", "#9bc9cc", label, anchor="rm")
    for i, thumb in enumerate(thumbs):
        x, y = 36 + (i % 3) * 580, 102 + (i // 3) * 588
        draw.rounded_rectangle((x, y, x+567, y+575), radius=14, fill="#202d3c")
        draw.text((x+23, y+30), VIEWS[i][0], "#f2f5fa", label, anchor="lm")
        draw.text((x+542, y+30), VIEWS[i][1], "#90c7ca", small, anchor="rm")
        sheet.paste(thumb, (x+24, y+52), thumb)
    info=d.get("pose",{}).get("note","仅显示默认可见部件")
    draw.text((46, 1290), "左右按角色自身方向  ·  六图同一比例  ·  "+info, "#acbdce", small, anchor="lm")
    draw.text((1754, 1290), f'ID  {d["skinId"]}', "#acbdce", small, anchor="rm")
    return sheet


def build(root, source, d, *, posed=None):
    manifest = signature(d)
    manifest["files"] = {}
    thumbs = []

    def save(image, name):
        path = root / name
        image.save(path, compress_level=3)
        manifest["files"][name] = dict(file=name, bytes=path.stat().st_size, sha256=sha(path))

    require(bool(d.get("pose")) == (posed is not None), "姿势与几何体来源不符")
    images = render(source, manifest["visible"], manifest.get("opaqueMaterials", ()),posed=posed)
    for name, image in zip(FILES[:-1], images, strict=True):
        box = image.getbbox()
        require(box and min(box[0], box[1], SIZE-box[2], SIZE-box[3]) > 0, f"{name} 空白或触边")
        save(image, name)
        image.thumbnail((520, 520), Image.Resampling.LANCZOS)
        thumbs.append(image)
    save(overview(d, thumbs), OVERVIEW)
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), "utf8")


def ensure(folder, d):
    """独立锁和清单允许在采集视频时离线补图，绝不回写档案。"""
    check_model(folder, d["model"])
    source = folder / "完整模型.glb"
    dest = folder / "六视图"
    locks = RUNTIME / "六视图锁"
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / (folder.name + ".lock")).open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("该英雄正在生成六视图") from exc
        try:
            verify(folder, d)
            return "已校验，跳过"
        except (ValueError, KeyError, TypeError, OSError, SyntaxError):
            pass
        require(shutil.disk_usage(folder).free >= 12 * 1024**3, "剩余空间不足 12 GiB")
        with tempfile.TemporaryDirectory(dir=RUNTIME, prefix=".views-") as tmp:
            stage = Path(tmp) / "六视图"
            stage.mkdir()
            build(stage, source, d)
            verify(Path(tmp), d)
            require(sha(source) == d["model"]["sha256"], "渲染期间模型发生变化")
            previous = folder / f"六视图.old-{time.time_ns()}"
            if dest.exists():
                require(dest.resolve() == folder.resolve() / "六视图" and dest.is_dir()
                        and all(p.is_file() and not p.is_symlink() and p.name in [*FILES, MANIFEST]
                                for p in dest.iterdir()),
                        "已有六视图目录包含其他文件，请先核对")
                dest.rename(previous)
            try:
                stage.rename(dest)
            except OSError:
                if previous.exists() and not dest.exists():
                    previous.rename(dest)
                raise
    return "已生成"

