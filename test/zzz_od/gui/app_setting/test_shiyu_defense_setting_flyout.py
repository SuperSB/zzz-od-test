"""式舆重置只作用于打开设置时的账号，运行中禁止操作。"""

from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from one_dragon.base.operation.application_run_record import AppRunRecord
from one_dragon_qt.services.app_setting.app_setting_manager import AppSettingManager
from one_dragon_qt.widgets.app_run_list import AppRunList
from zzz_od.application.shiyu_defense.shiyu_defense_app_setting import (
    ShiyuDefenseAppSetting,
)
from zzz_od.application.shiyu_defense.shiyu_defense_run_record import (
    ShiyuDefenseRunRecord,
)


@pytest.fixture
def flyout(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    qt = QApplication.instance() or QApplication([])
    ctx = Mock(current_instance_idx=2)
    ctx.run_context.is_context_stop = True
    parent = QWidget()
    app_list = AppRunList(ctx, parent=parent)
    refresh = Mock()
    monkeypatch.setattr(app_list, 'update_cards_display', refresh)
    view = ShiyuDefenseAppSetting.get_setting_cls()(ctx, 'default', parent)
    view.init_config()
    yield view, refresh
    parent.deleteLater()
    qt.processEvents()


def test_reset_clears_current_record_and_refreshes_card(flyout, test_context, monkeypatch):
    view, refresh = flyout
    manager = AppSettingManager(test_context)
    manager.discover()
    assert 'shiyu_defense' in manager.settable_app_ids

    monkeypatch.setattr(ShiyuDefenseRunRecord, '_get_yaml_file_paths', lambda self: (None, None, None))
    record = ShiyuDefenseRunRecord(Mock(critical_max_node_idx=5), instance_idx=2)
    record.data['critical_history'] = [1, 2]
    record.update_status(AppRunRecord.STATUS_SUCCESS)
    lookup = view.ctx.run_context.get_run_record
    lookup.return_value = record

    view.reset_btn.click()

    lookup.assert_called_once_with(app_id='shiyu_defense', instance_idx=2)
    assert record.run_status_under_now == AppRunRecord.STATUS_WAIT
    assert record.critical_history == []
    refresh.assert_called_once()
    assert not view.reset_btn.isEnabled()


@pytest.mark.parametrize('running', [True, False], ids=['started', 'switched-account'])
def test_stale_flyout_cannot_reset(flyout, running):
    view, refresh = flyout
    if running:
        view.ctx.run_context.is_context_stop = False
    else:
        view.ctx.current_instance_idx = 3
    view.reset_btn.click()
    view.ctx.run_context.get_run_record.assert_not_called()
    refresh.assert_not_called()
