import imaplib
import csv
import email
from email.header import decode_header

# 常见的IMAP服务器和端口
IMAP_SERVERS = {
    'gmail.com': ('imap.gmail.com', 993),
    'yahoo.com': ('imap.mail.yahoo.com', 993),
    'outlook.com': ('imap-mail.outlook.com', 993),
    'hotmail.com': ('imap-mail.outlook.com', 993),
    'live.com': ('imap-mail.outlook.com', 993),
    'firstmail.ltd': ('imap.firstmail.ltd', 993),
}


# 根据邮箱地址猜测IMAP服务器和端口
def guess_imap_server(email_address):
    domain = email_address.split('@')[-1]
    return IMAP_SERVERS.get(domain, (f'imap.{domain}', 993))


# 读取CSV文件中的用户名和密码
def read_credentials(csv_file):
    credentials = []
    with open(csv_file, mode='r', encoding='utf-8') as file:
        reader = csv.DictReader(file)
        for row in reader:
            credentials.append((row['username'], row['password'], row['host']))
    return credentials


# 连接并接收邮件
def fetch_emails(username, password,host):
    try:
        if host:
            imap_server, imap_port = host, 993
        else:
            imap_server, imap_port = guess_imap_server(username)
        # 连接到邮件服务器
        mail = imaplib.IMAP4_SSL(imap_server, imap_port)
        mail.login(username, password)
        mail.select('inbox')

        # 搜索所有未读邮件
        status, messages = mail.search(None, 'UNSEEN')
        email_ids = messages[0].split()

        emails = []
        for email_id in email_ids:
            status, msg_data = mail.fetch(email_id, '(RFC822)')
            for response_part in msg_data:
                if isinstance(response_part, tuple):
                    msg = email.message_from_bytes(response_part[1])
                    subject, encoding = decode_header(msg['Subject'])[0]
                    if isinstance(subject, bytes):
                        subject = subject.decode(encoding if encoding else 'utf-8')
                    emails.append({
                        'subject': subject,
                        'from': msg.get('From'),
                        'to': msg.get('To'),
                        'date': msg.get('Date')
                    })
        mail.logout()
        return emails
    except Exception as e:
        print(f"Failed to fetch emails for {username}: {e}")
        return []


# 读取存储在CSV文件中的用户名和密码
csv_file = 'accounts.csv'
credentials = read_credentials(csv_file)

# 批量接收邮件
for username, password, host in credentials:
    print(f"Fetching emails for {username}...")
    emails = fetch_emails(username, password, host)
    for email in emails:
        print(f"Subject: {email['subject']}, From: {email['from']}, Date: {email['date']}")
