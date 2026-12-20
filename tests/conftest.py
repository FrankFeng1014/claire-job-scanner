"""所有测试默认不联网：外部招聘渠道替换为空（需要的测试自己设置）。"""
import pytest

from scanner import channels


@pytest.fixture(autouse=True)
def _no_channels(monkeypatch):
    monkeypatch.setattr(channels, "CHANNELS", {})


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch):
    monkeypatch.setenv("SCANNER_BROWSER", "0")


@pytest.fixture(autouse=True)
def _no_details(monkeypatch):
    monkeypatch.setenv("SCANNER_DETAILS", "0")


@pytest.fixture(autouse=True)
def _fast_gate(monkeypatch):
    """测试里 Workday 闸门不真的等待。"""
    from scanner import adapters
    monkeypatch.setattr(adapters, "GATES", {})
    real = adapters.WorkdayGate
    monkeypatch.setattr(adapters, "WorkdayGate", lambda interval=0, slow=0, budget=60: real(0, 0, budget))
