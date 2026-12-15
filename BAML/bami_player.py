"""Start only the local cooperating test build, never the configured game."""
import subprocess
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated as iso


def main():
    player = iso.ROOT / "offline" / "Player" / "BamiTest.exe"
    iso.check_path(player)
    if not player.is_file():
        raise FileNotFoundError("缺少已集成 BamiScene 的独立测试程序 " + str(player))
    session = iso.build()
    print("测试会话",session,flush=True)
    return subprocess.run([str(player), "--bami-session", str(session)], cwd=player.parent).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(str(exc))
        sys.exit(1)
