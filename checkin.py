"""Read today's GLaDOS ledger once. Only the user submits on the website."""

import json
import os
import re
import sys
from datetime import datetime
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from zoneinfo import ZoneInfo

BEIJING = ZoneInfo('Asia/Shanghai')
PAGE = 'https://glados.cloud/console/checkin'


class CheckinError(Exception):
    pass


def day_of(value):
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r'\d+(?:\.\d+)?', str(value)):
            seconds = float(value)
            if seconds > 100_000_000_000:
                seconds /= 1000
            return datetime.fromtimestamp(seconds, BEIJING).date()
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.astimezone(BEIJING).date() if dt.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def checked_today(data, today):
    code = data.get('code') if isinstance(data, dict) else None
    if code == -2:
        raise CheckinError('登录已失效；请在官网查看，并更新同一次登录的两项 Secrets。')
    if type(code) is not int or code != 0 or not isinstance(data.get('history'), list):
        raise CheckinError('无法确认积分流水。')
    for entry in data['history']:
        if not isinstance(entry, dict) or not isinstance(entry.get('business'), str):
            raise CheckinError('无法识别积分流水。')
        if re.search(r'\bcheck[ -]?in\b', entry['business'], re.I):
            day = day_of(entry.get('time'))
            if day is None:
                raise CheckinError('签到时间格式不明确。')
            if day == today:
                return True
    return False


def read_points(env):
    cookie = re.sub(r'^cookie:\s*', '', env.get('GLADOS_COOKIE', '').strip(), flags=re.I)
    ua = env.get('GLADOS_USER_AGENT', '').strip()
    if not ua or '=' not in cookie or any(c in cookie + ua for c in '\r\n'):
        raise CheckinError('请检查 GLADOS_COOKIE 和 GLADOS_USER_AGENT。')
    # A single read-only request. Never follow redirects or forward cookies elsewhere.
    conn = HTTPSConnection('glados.cloud', timeout=12)
    try:
        conn.request('GET', '/api/user/points', headers={'Cookie': cookie, 'User-Agent': ua})
        response = conn.getresponse()
        if response.status != 200:
            raise CheckinError(f'积分查询返回 HTTP {response.status}。')
        return json.loads(response.read(2_000_000))
    finally:
        conn.close()


def main():
    today = datetime.now(BEIJING).date()
    try:
        # Persist before network access so even timeouts consume the local attempt.
        state = Path.home() / '.glados-checkin'
        state.mkdir(mode=0o700, exist_ok=True)
        (state / today.isoformat()).touch(exist_ok=False)
    except FileExistsError:
        print('今天已尝试查询，跳过。此次未核验签到。')
        return 0
    except OSError:
        print('无法保存今日查询记录，已停止，未访问官网。')
        return 1
    try:
        if checked_today(read_points(os.environ), today):
            print(f'{today} 北京时间今日签到流水已确认。')
            return 0
        message = '未查到今日签到流水，请先看官网状态，未签到时再点一次 Checkin。'
    except CheckinError as error:
        message = str(error)
    except (OSError, ValueError, HTTPException):
        message = '无法读取积分，签到状态未知。'
    print(f'{message} 未自动提交，不重试。{PAGE}')
    if summary := os.getenv('GITHUB_STEP_SUMMARY'):
        with open(summary, 'a', encoding='utf-8') as out:
            print(f'{message} [打开官网签到页]({PAGE})', file=out)
    return 1


if __name__ == '__main__':
    sys.exit(main())
