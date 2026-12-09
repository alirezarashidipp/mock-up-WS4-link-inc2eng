from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def read_prompt(path, key="system_prompt"):
    with path.open(encoding="utf-8-sig") as stream:
        settings = yaml.safe_load(stream)
    prompt = settings.get(key) if isinstance(settings, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError(f"{path.name} requires a nonblank {key}.")
    return prompt


def read_definitions(config_dir=CONFIG_DIR):
    selection_path = config_dir / "linking_fields.yml"
    with selection_path.open(encoding="utf-8-sig") as stream:
        selection = yaml.safe_load(stream)

    definitions = {}
    for source in ("incident", "engagement"):
        key = f"{source}_fields"
        fields = selection.get(key) if isinstance(selection, dict) else None
        if not isinstance(fields, list) or not fields or not all(isinstance(name, str) and name.strip() for name in fields):
            raise ValueError(f"{selection_path.name} requires a nonempty list of column names in {key}.")
        if len(set(fields)) != len(fields):
            raise ValueError(f"Duplicate column in {selection_path.name} under {key}.")
        path = config_dir / f"{source}_columns.yml"
        with path.open(encoding="utf-8-sig") as stream:
            available = yaml.safe_load(stream)["definitions"]
        for name in fields:
            if name not in available:
                raise ValueError(f"{name} in {key} needs a definition in {path.name}.")
        definitions[source] = {field: available[field] for field in fields}
    return definitions
