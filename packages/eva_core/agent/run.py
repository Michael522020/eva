"""命令行：对一条样本跑出回复决定。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from eva_core.agent.runtime import make_deps, run_message
from eva_core.channels.alibaba import AlibabaAdapter
from eva_core.channels.email import EmailAdapter
from eva_core.channels.whatsapp import WhatsAppAdapter
from eva_core.config import load_settings
from eva_core.logging import configure_logging


def load_sample(path: Path, settings):
    payload = json.loads(path.read_text(encoding="utf-8"))
    name = path.name
    if "alibaba" in name:
        return AlibabaAdapter(settings).parse(payload)
    if "whatsapp" in name:
        return WhatsAppAdapter(settings).parse(payload)
    return EmailAdapter().parse(payload)


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", required=True)
    args = parser.parse_args()
    settings = load_settings()
    message = load_sample(Path(args.sample), settings)
    decision = run_message(message, make_deps(settings))
    print(decision.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
