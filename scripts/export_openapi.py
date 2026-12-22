"""Write the API description the web app's types are generated from. Then run `npm run types` in web/."""

import json
from pathlib import Path

from tierzero.api.app import create_app

target = Path(__file__).parents[1] / "web" / "src" / "api" / "openapi.json"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(create_app().openapi(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
