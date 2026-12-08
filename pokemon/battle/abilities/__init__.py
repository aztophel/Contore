from __future__ import annotations

import importlib
import pkgutil

for _mod_info in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_mod_info.name}")
