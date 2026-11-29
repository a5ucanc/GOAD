"""Bash helpers of goad.sh, run in isolation (each function is cut out of the script)."""
import subprocess
from pathlib import Path

GOAD_SH = Path(__file__).resolve().parents[2] / 'goad.sh'


def _run(functions, body, config):
    script = f'CONFIG={config}\nsource <(sed -n "/^{functions[0]}()/,/^}}/p" {GOAD_SH})\n'
    for name in functions[1:]:
        script += f'source <(sed -n "/^{name}()/,/^}}/p" {GOAD_SH})\n'
    return subprocess.run(['bash', '-c', script + body], capture_output=True, text=True, check=True).stdout


def test_config_value_strips_inline_comment(tmp_path):
    config = tmp_path / 'config.yml'
    config.write_text('ca_certs_dir: C:\\goad\\certs          # see below; unset by default\n')
    assert _run(['config_value'], 'config_value ca_certs_dir X', config) == 'C:\\goad\\certs\n'


def test_config_value_quotes_and_default(tmp_path):
    config = tmp_path / 'config.yml'
    config.write_text('vmnet: "VMnet3"\r\n')
    assert _run(['config_value'], 'config_value vmnet VMnet2; config_value ip_range 192.168.56', config) == \
        'VMnet3\n192.168.56\n'


def test_ensure_config_key_appends_after_missing_newline(tmp_path):
    config = tmp_path / 'config.yml'
    config.write_text('vmnet: VMnet2')
    _run(['ensure_config_key'], 'ensure_config_key ca_certs_dir "C:\\goad\\certs"; ensure_config_key ca_certs_dir Y',
         config)
    assert config.read_text() == 'vmnet: VMnet2\nca_certs_dir: C:\\goad\\certs\n'
