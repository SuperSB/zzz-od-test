"""式舆防卫战选关、战斗失败收尾与运行记录回归。"""

from unittest.mock import Mock

import pytest
from test.harness.fixture_controller import (
    FixtureController,
    enter_running_state,
    fast_sleep,
    reset_running_state,
)

from one_dragon.base.operation.application_run_record import AppRunRecord
from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum
from zzz_od.application.shiyu_defense.shiyu_defense_app import (
    BackToNormalWorld,
    ShiyuDefenseApp,
    ShiyuDefenseBattle,
)
from zzz_od.application.shiyu_defense.shiyu_defense_run_record import (
    ShiyuDefenseRunRecord,
)
from zzz_od.application.shiyu_defense.shiyu_defense_team_utils import (
    DefensePhaseTeamInfo,
)


@pytest.fixture
def app(test_context, monkeypatch) -> ShiyuDefenseApp:
    config = Mock(critical_max_node_idx=5)
    monkeypatch.setattr(ShiyuDefenseRunRecord, '_get_yaml_file_paths', lambda self: (None, None, None))
    record = ShiyuDefenseRunRecord(config, instance_idx=99)
    run_context = test_context.run_context
    monkeypatch.setattr(run_context, 'get_config', Mock(return_value=config))
    monkeypatch.setattr(run_context, 'get_run_record', Mock(return_value=record))
    monkeypatch.setattr(run_context, 'is_app_need_notify', lambda _: False)
    controller = FixtureController(test_context)
    controller.set_phases([{'frame': ('式舆防卫战', '挑战结果-下一防线')}])
    monkeypatch.setattr(test_context, 'controller', controller)
    return ShiyuDefenseApp(test_context)


def _execute_from(app, monkeypatch, start):
    """只替换流程入口，后续按应用真实的边、重试和结束逻辑执行。"""
    monkeypatch.setattr(app, '_add_check_game_node', lambda _: app._node_map[start])
    enter_running_state(app.ctx)
    try:
        with fast_sleep(app):
            return app.execute()
    finally:
        reset_running_state(app.ctx, app)


@pytest.mark.parametrize('multi_room', [False, True], ids=['second-half', 'multi-room'])
def test_failed_battle_survives_return_to_world(app, monkeypatch, multi_room):
    team = DefensePhaseTeamInfo([], [])
    team.team_idx = 2
    app.current_node_idx = 5 if multi_room else 3
    app.phase_team_list = [DefensePhaseTeamInfo([], []), team]
    app.phase_idx = 1
    app.room_teams = [team]
    app.current_room_team_idx = team.team_idx
    monkeypatch.setattr(app, 'round_by_find_and_click_area', Mock(return_value=app.round_success('出战')))
    monkeypatch.setattr(app, 'round_by_find_area', Mock(return_value=app.round_success('战报')))
    monkeypatch.setattr(ShiyuDefenseBattle, 'execute', Mock(return_value=OperationResult(False, '移动失败')))
    back = Mock(return_value=OperationResult(True))
    monkeypatch.setattr(BackToNormalWorld, 'execute', back)

    result = _execute_from(app, monkeypatch, '多间-出战' if multi_room else '自动战斗')

    back.assert_called_once()
    assert not result.success and result.status == '移动失败'
    assert app.run_record.run_status_under_now == AppRunRecord.STATUS_FAIL
    assert app.run_record.critical_history == []
    assert not team.is_completed


def test_next_node_retry_exhaustion_does_not_claim_rewards(app, monkeypatch):
    app.current_node_idx = 5
    app.run_record.data['critical_history'] = [1, 2, 3, 4, 5]
    monkeypatch.setattr(app, 'round_by_find_area', Mock(return_value=app.round_retry()))
    monkeypatch.setattr(app, 'round_by_find_and_click_area', Mock(return_value=app.round_retry('未找到退出')))
    click = Mock(return_value=app.round_success())
    monkeypatch.setattr(app, 'round_by_click_area', click)
    back = Mock(return_value=OperationResult(True))
    monkeypatch.setattr(BackToNormalWorld, 'execute', back)

    result = _execute_from(app, monkeypatch, '下一节点')

    back.assert_called_once()
    click.assert_not_called()
    assert not result.success and result.status == '未找到退出'
    assert app.run_record.run_status_under_now == AppRunRecord.STATUS_FAIL


def test_selected_node_survives_progress_disappearing(app, monkeypatch):
    """从 2/5 选择第三防线，进入编队画面后进度消失，不能重新从第一防线算。"""
    progress = Mock(side_effect=[{'2/5': []}, {}])
    monkeypatch.setattr(app.ctx.ocr, 'crop_and_run_ocr', progress)
    click = Mock(side_effect=[app.round_success('节点-03'), app.round_retry()])
    monkeypatch.setattr(app, 'round_by_find_and_click_area', click)
    monkeypatch.setattr(app, 'round_by_find_area', Mock(return_value=app.round_success('下一步')))
    with fast_sleep(app):
        assert app.choose_node_idx().result == OperationRoundResultEnum.WAIT
        assert app.choose_node_idx().is_success
    assert app.current_node_idx == 3
    click.assert_called_once()


@pytest.mark.parametrize('text', ['2', '0/0'])
def test_incomplete_progress_cannot_claim_rewards(app, monkeypatch, text):
    monkeypatch.setattr(app.ctx.ocr, 'crop_and_run_ocr', Mock(return_value={text: []}))
    with fast_sleep(app):
        assert app.choose_node_idx().result == OperationRoundResultEnum.RETRY
    assert app.config.critical_max_node_idx == 5


def test_last_room_win_records_node_and_claims_rewards(app, monkeypatch):
    app.current_node_idx = 5
    app.room_teams = [DefensePhaseTeamInfo([], []) for _ in range(3)]
    app.room_teams[0].is_completed = app.room_teams[1].is_completed = True
    app.current_room_idx = 2
    app.current_room_team_idx = 3
    monkeypatch.setattr(ShiyuDefenseBattle, 'execute', Mock(return_value=OperationResult(True)))
    monkeypatch.setattr(app, 'round_by_find_and_click_area', Mock(return_value=app.round_success('战斗结束-退出')))
    monkeypatch.setattr(app, 'round_by_goto_screen', Mock(return_value=app.round_success()))
    monkeypatch.setattr(app, 'round_by_find_area', Mock(return_value=app.round_success()))
    click = Mock(return_value=app.round_success())
    monkeypatch.setattr(app, 'round_by_click_area', click)
    monkeypatch.setattr(BackToNormalWorld, 'execute', Mock(return_value=OperationResult(True)))

    result = _execute_from(app, monkeypatch, '多间-战斗')

    assert result.success and app.room_teams[2].is_completed
    assert app.run_record.critical_history == [5]
    click.assert_called_once_with('式舆防卫战', '全部领取')


def test_all_finished_still_claims_rewards(app, monkeypatch):
    monkeypatch.setattr(app.ctx.ocr, 'crop_and_run_ocr', Mock(return_value={'5/5': []}))
    monkeypatch.setattr(app, 'round_by_find_area', Mock(return_value=app.round_success()))
    click = Mock(return_value=app.round_success())
    monkeypatch.setattr(app, 'round_by_click_area', click)
    monkeypatch.setattr(BackToNormalWorld, 'execute', Mock(return_value=OperationResult(True)))

    result = _execute_from(app, monkeypatch, '选择节点')

    click.assert_called_once_with('式舆防卫战', '全部领取')
    assert result.success
    assert app.run_record.run_status_under_now == AppRunRecord.STATUS_SUCCESS
