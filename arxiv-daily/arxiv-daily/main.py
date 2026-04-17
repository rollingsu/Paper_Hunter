"""
arxiv-daily: 每日抓取 arxiv 指定关键词的最新论文并发送到邮箱。

环境变量(必填):
  KEYWORDS         : 用英文逗号分隔的三个关键词, 例如: "large language model,diffusion model,reinforcement learning"
  MAX_PER_KEYWORD  : 每个关键词返回的论文数上限, 默认 5
  DAYS_BACK        : 回看多少天内的论文, 默认 1
  SMTP_HOST        : SMTP 服务器地址, 例如 smtp.gmail.com / smtp.qq.com
  SMTP_PORT        : SMTP 端口, 默认 465 (SSL)
  SMTP_USER        : 发件人邮箱
  SMTP_PASS        : 邮箱授权码/应用专用密码 (不是登录密码!)
  MAIL_TO          : 收件人邮箱 (可与 SMTP_USER 相同)
"""

import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from html import escape

import arxiv


# -------- 配置 --------
KEYWORDS = [k.strip() for k in os.environ.get("KEYWORDS", "").split(",") if k.strip()]
MAX_PER_KEYWORD = int(os.environ.get("MAX_PER_KEYWORD", "5"))
DAYS_BACK = int(os.environ.get("DAYS_BACK", "1"))

SMTP_HOST = os.environ["SMTP_HOST"]
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
SMTP_USER = os.environ["SMTP_USER"]
SMTP_PASS = os.environ["SMTP_PASS"]
MAIL_TO = os.environ.get("MAIL_TO", SMTP_USER)


def search_arxiv(keyword: str, max_results: int, days_back: int):
    """在 arxiv 上搜索 keyword, 按提交时间倒序, 返回 days_back 天内的论文。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)

    # 在标题和摘要中搜索关键词
    query = f'(ti:"{keyword}" OR abs:"{keyword}")'

    search = arxiv.Search(
        query=query,
        max_results=max_results * 5,  # 多取一些,过滤掉旧论文后再截断
        sort_by=arxiv.SortCriterion.SubmittedDate,
        sort_order=arxiv.SortOrder.Descending,
    )

    client = arxiv.Client(page_size=50, delay_seconds=3, num_retries=3)

    results = []
    for paper in client.results(search):
        # 只要 days_back 天内的
        if paper.published < cutoff:
            break
        results.append(paper)
        if len(results) >= max_results:
            break
    return results


def paper_to_html(paper) -> str:
    authors = ", ".join(a.name for a in paper.authors[:5])
    if len(paper.authors) > 5:
        authors += " et al."
    date = paper.published.strftime("%Y-%m-%d")
    # 摘要通常有换行,替换为空格
    summary = " ".join(paper.summary.split())
    if len(summary) > 400:
        summary = summary[:400] + "..."

    categories = ", ".join(paper.categories)

    return f"""
    <div style="margin-bottom:22px;padding:14px;border-left:3px solid #0366d6;background:#f6f8fa;border-radius:4px;">
      <div style="font-size:15px;font-weight:600;margin-bottom:6px;">
        <a href="{escape(paper.entry_id)}" style="color:#0366d6;text-decoration:none;">{escape(paper.title)}</a>
      </div>
      <div style="font-size:12px;color:#586069;margin-bottom:8px;">
        {escape(authors)} · {date} · {escape(categories)}
      </div>
      <div style="font-size:13px;color:#24292e;line-height:1.55;">
        {escape(summary)}
      </div>
      <div style="margin-top:8px;font-size:12px;">
        <a href="{escape(paper.pdf_url)}" style="color:#0366d6;margin-right:12px;">PDF</a>
        <a href="{escape(paper.entry_id)}" style="color:#0366d6;">arxiv</a>
      </div>
    </div>
    """


def build_email(results_by_keyword: dict) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    total = sum(len(v) for v in results_by_keyword.values())

    sections = []
    for keyword, papers in results_by_keyword.items():
        if papers:
            papers_html = "".join(paper_to_html(p) for p in papers)
        else:
            papers_html = (
                '<div style="color:#6a737d;font-style:italic;padding:10px;">'
                f"最近 {DAYS_BACK} 天内未找到匹配论文</div>"
            )
        sections.append(f"""
        <h2 style="font-size:18px;color:#24292e;border-bottom:2px solid #e1e4e8;padding-bottom:6px;margin-top:28px;">
          🔍 {escape(keyword)} <span style="font-size:13px;color:#6a737d;font-weight:normal;">({len(papers)} 篇)</span>
        </h2>
        {papers_html}
        """)

    body = f"""
    <html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;max-width:720px;margin:0 auto;padding:20px;color:#24292e;">
      <h1 style="font-size:22px;margin-bottom:4px;">📚 arxiv 每日论文推送</h1>
      <div style="color:#6a737d;font-size:13px;margin-bottom:20px;">
        {today} · 共 {total} 篇 · 覆盖 {len(results_by_keyword)} 个关键词
      </div>
      {"".join(sections)}
      <hr style="margin-top:30px;border:none;border-top:1px solid #e1e4e8;">
      <div style="color:#959da5;font-size:11px;margin-top:10px;">
        由 arxiv-daily 自动生成 · Powered by GitHub Actions
      </div>
    </body></html>
    """
    return body


def send_email(html_body: str, total: int):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"📚 arxiv 每日 · {datetime.now().strftime('%m-%d')} · {total} 篇新论文"
    msg["From"] = formataddr(("arxiv-daily", SMTP_USER))
    msg["To"] = MAIL_TO
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    context = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context) as server:
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(SMTP_USER, [MAIL_TO], msg.as_string())
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls(context=context)
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(SMTP_USER, [MAIL_TO], msg.as_string())


def main():
    if not KEYWORDS:
        raise SystemExit("❌ 未设置 KEYWORDS 环境变量")

    print(f"📝 关键词: {KEYWORDS}")
    print(f"📅 回看 {DAYS_BACK} 天, 每个关键词最多 {MAX_PER_KEYWORD} 篇")

    results_by_keyword = {}
    for kw in KEYWORDS:
        print(f"\n🔎 搜索: {kw}")
        papers = search_arxiv(kw, MAX_PER_KEYWORD, DAYS_BACK)
        print(f"   找到 {len(papers)} 篇")
        results_by_keyword[kw] = papers

    total = sum(len(v) for v in results_by_keyword.values())
    html = build_email(results_by_keyword)

    print(f"\n📬 正在发送邮件到 {MAIL_TO} ...")
    send_email(html, total)
    print(f"✅ 已发送 {total} 篇论文")


if __name__ == "__main__":
    main()
