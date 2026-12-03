"""Show which settings the backend actually loads, without revealing secret values (local dev tool).

    .\\.venv\\Scripts\\python.exe -m backend.devtools.env_check
"""

from __future__ import annotations

import os
import pathlib

from backend.config import Settings


def main() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    env = root / ".env"
    print("cwd:", os.getcwd())
    print(".env at project root exists:", env.is_file())
    if env.is_file():
        raw = env.read_bytes()
        print("starts with UTF-8 BOM:", raw.startswith(b"\xef\xbb\xbf"), "| UTF-16:", raw[:2] in (b"\xff\xfe", b"\xfe\xff"))
        for line in raw.decode("utf-8", "replace").splitlines():
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            secret = any(t in k.upper() for t in ("KEY", "SECRET", "TOKEN", "CODE"))
            quotes = "\"'"
            quoted = v[:1] in quotes
            spaces = " " in v.strip(quotes)
            shown = f"<set, {len(v)} chars, quoted={quoted}, inner spaces={spaces}>" if secret else v
            print(f"  {k.strip()!r} = {shown}")
    s = Settings()
    print("Settings() from this cwd: key set =", bool(s.gemini_key_value), "| key length =", len(s.gemini_key_value),
          "| model =", repr(s.gemini_model), "| mode =", s.whisphand_mode, "| tool_mode =", s.tool_mode,
          "| input_path =", s.input_path)


if __name__ == "__main__":
    main()
