import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Config
from app import create_app
from app.services.acceptance import run_all_acceptance_tests


def main():
    app = create_app()
    with app.app_context():
        results = run_all_acceptance_tests()
        out_path = Config.PROCESSED_DATA_DIR / "acceptance_test_evidence.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(json.dumps(results, indent=2))
        if not results.get("all_passed"):
            sys.exit(1)


if __name__ == "__main__":
    main()
