"""The hashes a container batch pins: harness.pin's three lines, with the settings the container's runs use.

    python repro/container/pin_container.py --model /out/_driver/model.json      (from the project folder)

harness.pin computes config_hash with the default settings, and those have kernel_sandbox on. Every container run
passes --no-kernel-sandbox to harness.run_task, which then builds its settings as
Settings.from_overrides(kernel_sandbox=False), so its config_hash differs from harness.pin's and the run would refuse
to start against that pin. This module is harness/pin.py with that one setting changed (harness/ itself stays as
committed). It prints H_CONFIG, H_B1 and H_B2D1 as shell assignments, as harness.pin does.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from harness.hook import hook_spec_for  # noqa: E402
from harness.model import load_model_config, public_view  # noqa: E402
from harness.run_task import hook_source  # noqa: E402
from harness.settings import Settings, config_hash, tool_versions  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model", required=True)
    args = ap.parse_args(argv)
    settings = Settings.from_overrides(kernel_sandbox=False)       # as run_task --no-kernel-sandbox builds them
    model_public = public_view(load_model_config(args.model))
    print(f"H_CONFIG={config_hash(settings, model_public, tool_versions(Path(sys.prefix)))}")
    print(f"H_B1={hook_source(hook_spec_for('B1'), Path('.'))['hash']}")
    print(f"H_B2D1={hook_source(hook_spec_for('B2'), Path('.'))['hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
