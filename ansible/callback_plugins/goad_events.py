"""Emit one machine-readable line per playbook event so goad can draw a progress view.

The default stdout callback keeps writing the normal output (goad sends it to the log). This callback adds
lines that start with MARKER and carry one JSON object; goad reads them and keeps them out of the log.
"""
import json
import sys

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = '''
    name: goad_events
    type: aggregate
    short_description: progress events for the goad terminal view
    description: Writes one JSON line per play, task and host result to stdout, prefixed with a marker.
'''

MARKER = '\x1egoad '
_MESSAGE_LIMIT = 2000


def _message(result: dict) -> str:
    for key in ('msg', 'stderr', 'exception', 'reason'):
        value = result.get(key)
        if value:
            text = value if isinstance(value, str) else json.dumps(value)
            return text.strip()[:_MESSAGE_LIMIT]
    return ''


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'aggregate'
    CALLBACK_NAME = 'goad_events'
    CALLBACK_NEEDS_ENABLED = True

    def _emit(self, **event) -> None:
        sys.stdout.write(MARKER + json.dumps(event) + '\n')
        sys.stdout.flush()

    def v2_playbook_on_start(self, playbook):
        self._emit(e='start', plays=len(playbook.get_plays()))

    def v2_playbook_on_play_start(self, play):
        self._emit(e='play', name=play.get_name().strip())

    def v2_playbook_on_task_start(self, task, is_conditional):
        self._emit(e='task', name=task.get_name().strip())

    def v2_playbook_on_handler_task_start(self, task):
        self._emit(e='task', name=task.get_name().strip())

    def _result(self, status: str, result, **extra) -> None:
        self._emit(e='result', status=status, host=result._host.get_name(), task=result._task.get_name().strip(),
                   **extra)

    def v2_runner_on_ok(self, result):
        self._result('changed' if result._result.get('changed') else 'ok', result)

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if ignore_errors:
            self._result('ok', result)
        else:
            self._result('failed', result, msg=_message(result._result))

    def v2_runner_on_unreachable(self, result):
        self._result('unreachable', result, msg=_message(result._result))

    def v2_runner_on_skipped(self, result):
        self._result('skipped', result)

    def v2_playbook_on_stats(self, stats):
        self._emit(e='end')
