import os, smtplib
from email.mime.text import MIMEText
from dotenv import load_dotenv
load_dotenv()

sender   = os.getenv("SMTP_SENDER")
password = os.getenv("SMTP_PASSWORD")
receiver = os.getenv("SMTP_RECEIVER")

print("From:", sender, "To:", receiver)
print("From:", repr(sender))
print("To:", repr(receiver))
print("Pass len:", len(password) if password else None)


msg = MIMEText("這是一封測試信：如果你看到這段，代表 SMTP 正常。", "plain", "utf-8")
msg["From"] = sender
msg["To"] = receiver
msg["Subject"] = "NewsBot 測試信"

try:
    # 方案 A：SSL 465
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as s:
        s.login(sender, password)
        s.send_message(msg)
    print("✅ 使用 465/SSL 寄送成功")
except Exception as e:
    print("❌ 465/SSL 失敗：", e)
    try:
        # 方案 B：STARTTLS 587
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as s:
            s.ehlo()
            s.starttls()
            s.login(sender, password)
            s.send_message(msg)
        print("✅ 使用 587/STARTTLS 寄送成功")
    except Exception as e2:
        print("❌ 587/STARTTLS 也失敗：", e2)
