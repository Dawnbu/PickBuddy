import os

import pytest

from market.providers_env import reload_providers


def test_hot_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_PROVIDER_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_TOKEN", "original")
    path = tmp_path / ".env"
    path.write_text("# provider\nDEMO_TOKEN=x=y$z#literal\n", encoding="utf8")
    reload_providers()
    assert os.environ["DEMO_TOKEN"] == "x=y$z#literal"
    path.write_text("DEMO_TOKEN=changed\nPROFILE_MASTER_KEY=x", encoding="utf8")
    with pytest.raises(ValueError):
        reload_providers()
    assert os.environ["DEMO_TOKEN"] == "x=y$z#literal"
    path.write_text("", encoding="utf8")
    reload_providers()
    assert os.environ["DEMO_TOKEN"] == "original"
