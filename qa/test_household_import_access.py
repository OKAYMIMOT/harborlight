from types import SimpleNamespace

import pytest

import smart_importer


def test_household_import_requires_admin(monkeypatch):
    monkeypatch.setattr(smart_importer, "_m", lambda: SimpleNamespace(AUTH_DISABLED=False))
    for target in ("households", "inventory", "donors", "contacts"):
        smart_importer._require_import_target(target, {"role": "admin"})
        for user in (None, {"role": "staff"}, {"role": "volunteer"}):
            with pytest.raises(smart_importer.HTTPException) as exc:
                smart_importer._require_import_target(target, user)
            assert exc.value.status_code == 403
