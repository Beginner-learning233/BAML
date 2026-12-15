"""Legacy local entry point for the BAML Mika switch."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
from baml.mods.mika import require, switch, GAME, MOD, BACKUP

if __name__ == "__main__":
    try:
        require(len(sys.argv)==2 and sys.argv[1] in ("backup","apply","restore","status"), "参数错误")
        switch(sys.argv[1], GAME, MOD, BACKUP)
    except Exception as exc:
        print("操作未完成", exc)
        sys.exit(1)
