"""项目路径均相对于技能脚本目录，允许连同英雄库一起迁移。"""
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
AGENTS = SCRIPTS.parents[2]
ROOT = AGENTS.parent
LIB = ROOT / "英雄库"
RUNTIME = AGENTS / "运行"
REPORTS = AGENTS / "报表"
FORM_DESIGN = AGENTS / "形态体系"
