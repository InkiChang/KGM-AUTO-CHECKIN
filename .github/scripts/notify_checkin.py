#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KGM 酷狗签到 — 企微通知内容生成器（用于替换 workflow 内联 heredoc）

读取:
  signin.log           签到日志
  CHECKIN_EXIT_CODE    签到 step 退出码(可为空)
  GITHUB_RUN_URL / GITHUB_REPOSITORY
输出:
  notify_content.json  企微 text 消息 content
  stdout               同样内容(便于 Actions 日志核对)

要点(2026-11-27): 上游 main.js 在「登录态过期/风控」时往往仍 exit 0，
只看 exit_code 会把失败报成 ✅正常。故从日志解析 error_code 与失败关键字，
失败时明确「原因 + 修复步骤」。
"""
import json
import os
import re
import subprocess

LOG_FILE = os.environ.get("SIGNIN_LOG", "signin.log")

ACCOUNT_KEYS = (
    "听歌领取成功", "次领取成功", "今天次数已用光", "今日已签到",
    "听歌领取失败", "次领取失败", "签到成功", "签到失败",
)

ERROR_CODE_HINTS = {
    "20006": "登录态校验失败：token 已过期，或被酷狗风控临时拦截（实测多为登录态到期）",
    "20018": "登录凭据已被服务端作废（账号在别处重新登录导致旧 token 失效）",
    "20010": "请求参数/签名异常（多伴随脚本或接口变更）",
    "20001": "系统繁忙或参数缺失",
}

# 非致命码：只解释，不判失败
NONFATAL_HINTS = {
    "30002": "今日领取次数已用光 —— 说明今天已领完，属正常",
    "30003": "今日听歌时长未达标（稍后重跑即可）",
}

FATAL_HINTS = (
    "获取账号信息失败", "登录凭据已失效", "需重新登录", "凭据失效",
    "Error:", "Traceback", "领取异常", "异常信息如下", "未配置或 USERINFO",
)

RE_ANSI = re.compile(r"\x1b\[[0-9;]*m")
RE_ERRCODE = re.compile(r"error_code\s*[:=]?\s*(\d{3,6})")


def read_lines():
    try:
        with open(LOG_FILE, encoding="utf-8", errors="ignore") as f:
            return [RE_ANSI.sub("", l).strip() for l in f if l.strip()]
    except Exception:
        return []


def main():
    lines = read_lines()
    exit_code = (os.environ.get("CHECKIN_EXIT_CODE") or "").strip()
    run_url = os.environ.get("GITHUB_RUN_URL", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "InkiChang/KGM-AUTO-CHECKIN")
    qr_wf_url = "https://github.com/{}/actions/workflows/二维码登录.yml".format(repo)

    accts, successes, fails, codes = [], [], [], []
    for l in lines:
        seg = l.split("] ", 1)[-1].strip() if l.startswith("[") else l
        if any(k in seg for k in ACCOUNT_KEYS):
            if seg not in accts:
                accts.append(seg[:160])
            if "失败" in seg:
                fails.append(seg[:160])
            elif "成功" in seg or "已签" in seg or "用光" in seg:
                successes.append(seg[:160])
        m = RE_ERRCODE.search(l)
        if m and m.group(1) not in codes:
            codes.append(m.group(1))
        if any(k in l for k in FATAL_HINTS):
            if seg not in fails and len(fails) < 12:
                fails.append(seg[:160])

    err_codes = [c for c in codes if c in ERROR_CODE_HINTS]
    failed = bool(fails) or bool(err_codes) or (exit_code not in ("", "0"))

    head_time = subprocess.run(["date", "-u", "+%m-%d %H:%M"],
                               capture_output=True, text=True).stdout.strip()

    if failed:
        if "20018" in codes:
            headline = "凭据已被作废，需重新扫码登录"
        elif "20006" in codes:
            headline = "登录态已过期，需重新扫码登录"
        elif err_codes:
            headline = "接口报错 error_code " + "/".join(err_codes)
        else:
            headline = "执行异常" + ("（exit {}）".format(exit_code)
                                   if exit_code not in ("", "0", "?") else "")
        title = "[KGM] 酷狗签到 {} ❌ {}".format(head_time, headline)
    else:
        title = "[KGM] 酷狗签到 {} ✅ 正常".format(head_time)

    msg = [title, "─" * 30, "📋 执行明细:"]
    if accts:
        msg += ["  · " + a for a in accts[-8:]]
    elif failed:
        msg.append("  ⚠️ 未产出账号执行记录（登录/鉴权阶段即失败，见下方原因）")
    else:
        msg.append("  ℹ️ 无账号执行记录（今日已签到跳过，或未配置账号）")
    if successes:
        msg.append("  ✔ 成功 {} 条".format(len(successes)))
    for c in codes:
        if c in NONFATAL_HINTS:
            msg.append("  ℹ️ error_code {}：{}".format(c, NONFATAL_HINTS[c]))

    if failed:
        msg.append("")
        msg.append("🚨 失败原因:")
        for c in err_codes[:3]:
            msg.append("  · error_code {} → {}".format(c, ERROR_CODE_HINTS[c]))
        shown = [x for x in fails if not RE_ERRCODE.search(x)] if err_codes else fails
        for x in shown[:5]:
            msg.append("  · " + x[:130])
        if not err_codes and not fails:
            msg.append("  · 签到进程退出码 {}".format(exit_code))

        msg.append("")
        msg.append("🛠 处理步骤（2 分钟内可完成）:")
        msg.append("  1. 打开二维码登录工作流（见下方链接）")
        msg.append("  2. Run workflow → 参数保持默认(1 / 否 / 否) → 运行")
        msg.append("  3. 在 run 页面或 Release(qr-<runId>) 打开 qr-1.png，")
        msg.append("     用 酷狗音乐 App → 扫一扫 → 确认登录（2 分钟内有效）")
        msg.append("  4. USERINFO 会自动更新，随后可手动重跑「签到」验证")
        msg.append("  🔗 " + qr_wf_url)
        if "20006" in codes:
            msg.append("  ℹ️ 若刚扫码不久仍报 20006，多半是风控限流：等 1 小时再重跑一次")
    else:
        msg.append("✅ 未发现异常")

    msg += ["─" * 30]
    if run_url:
        msg.append("📎 本次运行: " + run_url)

    content = "\n".join(msg)
    print(content)
    with open("notify_content.json", "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False)


if __name__ == "__main__":
    main()
