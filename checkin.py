import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import Error, TimeoutError, sync_playwright

BEIJING = ZoneInfo('Asia/Shanghai')
BASE = 'https://glados.cloud'
PAGE = BASE + '/console/checkin'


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
    if type(code) is not int or code != 0 or not isinstance(data.get('history'), list):
        raise CheckinError('读不到积分记录。')
    for entry in data['history']:
        if not isinstance(entry, dict) or not isinstance(entry.get('business'), str):
            raise CheckinError('积分记录格式有变。')
        if re.search(r'(?<![a-z0-9])check[ _-]?in(?![a-z0-9])', entry['business'], re.I):
            day = day_of(entry.get('time'))
            if day is None:
                raise CheckinError('无法识别签到日期。')
            if day == today:
                return True
    return False


def credentials(env):
    raw = re.sub(r'^cookie:\s*', '', env.get('GLADOS_COOKIE', '').strip(), flags=re.I)
    ua = env.get('GLADOS_USER_AGENT', '').strip()
    if not ua or any(c in raw + ua for c in '\r\n'):
        raise CheckinError('请检查 Cookie 和 User-Agent。')
    cookies = []
    for part in raw.rstrip(';').split(';'):
        name, sep, value = part.strip().partition('=')
        if not name or not sep or not value:
            raise CheckinError('请检查 Cookie 格式。')
        cookies.append({'name': name, 'value': value, 'url': BASE + '/'})
    return cookies, ua


def result(response, action):
    if response.status != 200:
        raise CheckinError(f'{action}失败（HTTP {response.status}）。')
    data = response.json()
    code = data.get('code') if isinstance(data, dict) else None
    if type(code) is not int:
        raise CheckinError(f'{action}结果无法识别。')
    if code == 6 or data.get('reason') == 'bot':
        raise CheckinError('官网拒绝了自动签到。')
    if code == -2 or data.get('reason') == 'device-mismatch':
        raise CheckinError('登录失效或设备不匹配，请更新 Cookie 和 User-Agent。')
    if code == 5 or data.get('reason') == 'turnstile':
        raise CheckinError('需要在官网完成验证。')
    if code not in (0, 1):
        raise CheckinError(f'{action}失败（错误码 {code}）。')
    return data


def submit_once(context, today):
    # Only forward the first submission caused by our click. A page retry or
    # a redirect must never turn one click into two requests.
    armed = False
    sent = False
    endpoint = re.compile(r'^' + re.escape(BASE) + r'/api/user/checkin/?(?:\?.*)?$')

    def guard(route):
        nonlocal sent
        if route.request.method != 'POST':
            return route.continue_()
        if not armed or sent or datetime.now(BEIJING).date() != today:
            return route.abort()
        sent = True
        try:
            response = route.fetch(max_retries=0, max_redirects=0, timeout=15000)
            if 300 <= response.status < 400:
                return route.fulfill(status=502, body='')
            route.fulfill(response=response)
        except Error:
            route.abort()

    context.route(endpoint, guard)
    page = context.new_page()
    try:
        doc = page.goto(PAGE, wait_until='domcontentloaded', timeout=25000)
        if not doc or doc.status != 200 or urlsplit(page.url)[:2] != urlsplit(BASE)[:2]:
            raise CheckinError('无法打开签到页。')
        button = page.get_by_role('button', name=re.compile(r'^(check[ -]?in|签到)$', re.I))
        button.wait_for(timeout=35000)
        with page.expect_response(lambda r: endpoint.match(r.url) and r.request.method == 'POST',
                                  timeout=30000) as captured:
            armed = True
            button.click(timeout=10000)
        return result(captured.value, '签到')
    except TimeoutError:
        if sent:
            raise CheckinError('已提交，暂时无法确认结果。') from None
        raise CheckinError('签到按钮未就绪，请在官网查看。') from None


def checkin(context, today):
    def recorded():
        response = context.request.get(BASE + '/api/user/points', timeout=12000,
                                       max_retries=0, max_redirects=0)
        return checked_today(result(response, '查询积分'), today)

    if recorded():
        return '今天已经签过了。'
    data = submit_once(context, today)
    if not recorded():
        raise CheckinError('已提交，暂未查到今天的签到记录。')
    if data['code'] == 1 or data.get('repeated') is True:
        return '今天已经签过了。'
    return '签到成功，已核对积分记录。'


def run():
    today = datetime.now(BEIJING).date()
    if os.getenv('DAY', today.isoformat()) != today.isoformat():
        raise CheckinError('任务已跨天，跳过本次签到。')
    cookies, ua = credentials(os.environ)
    state = Path.home() / '.glados-checkin'
    state.mkdir(mode=0o700, exist_ok=True)
    try:
        (state / today.isoformat()).touch(exist_ok=False)
    except FileExistsError:
        return '今天已运行过，跳过。'
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=False)
        try:
            context = browser.new_context(user_agent=ua, timezone_id='Asia/Shanghai',
                                          service_workers='block')
            context.add_cookies(cookies)
            return checkin(context, today)
        finally:
            browser.close()


def main():
    try:
        message = run()
    except CheckinError as error:
        message = str(error)
    except (Error, ValueError, OSError):
        message = '无法确认签到结果，请查看官网。'
    else:
        print(message)
        if summary := os.getenv('GITHUB_STEP_SUMMARY'):
            Path(summary).write_text(message + '\n', encoding='utf-8')
        return 0
    print(f'{message} {PAGE}')
    if summary := os.getenv('GITHUB_STEP_SUMMARY'):
        Path(summary).write_text(f'{message} [打开签到页]({PAGE})\n', encoding='utf-8')
    return 1


if __name__ == '__main__':
    sys.exit(main())
