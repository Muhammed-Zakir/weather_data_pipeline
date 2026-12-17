import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from loader import get_connection
from credentials import get_gmail_credentials
import time
import random
from smtplib import SMTPServerDisconnected, SMTPConnectError

def fetch_unemailed_logs(cursor):
    cursor.execute("""
        SELECT * FROM dq_log WHERE emailed = 0 ORDER BY
        CASE severity WHEN 'Critical' THEN 1 WHEN 'Warning' THEN 2 END,
        check_time;
        """)
    return cursor.fetchall()


def connect_with_gmail(gmail_address, gmail_app_password):
    try:
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465)
        server.login(gmail_address, gmail_app_password)
        return server
    except Exception as e:
        print(f"Gmail connection failed: {e}")
        return None


def format_logs_as_html(unemailed_logs):
    html = """
    <html>
    <body>
        <h2>Data Quality Logs</h2>
        <table border="1" cellpadding="6" cellspacing="0" style="border-collapse: collapse; font-family: Arial, sans-serif;">
            <tr style="background-color:#f2f2f2;">
                <th>Log ID</th>
                <th>Check Type</th>
                <th>Severity</th>
                <th>Observation Time</th>
                <th>Location</th>
                <th>Note</th>
                <th>Check Time</th>
            </tr>
    """
    for log in unemailed_logs:
        severity = log[2]
        if severity.lower() == "critical":
            row_color = "#ffcccc"  # light red
        elif severity.lower() == "warning":
            row_color = "#fff3cd"  # light yellow
        else:
            row_color = "#ffffff"  # default white

        html += f"""
            <tr style="background-color:{row_color};">
                <td>{log[0]}</td>
                <td>{log[1]}</td>
                <td>{log[2]}</td>
                <td>{log[3]}</td>
                <td>{log[4]}</td>
                <td>{log[5]}</td>
                <td>{log[6]}</td>
            </tr>
        """
    html += """
        </table>
    </body>
    </html>
    """
    return html


def build_dynamic_subject(unemailed_logs):
    # Count critical issues
    critical_count = sum(1 for log in unemailed_logs if log[2].lower() == "critical")
    if critical_count > 0:
        return f"[CRITICAL] Data Quality Alert — {critical_count} issues"
    else:
        return f"Data Quality Alert — {len(unemailed_logs)} issues"


def send_email(server, gmail_address, unemailed_logs):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = build_dynamic_subject(unemailed_logs)
    msg["From"] = gmail_address
    msg["To"] = gmail_address

    # Plain text fallback
    plain_text = "Please find the unemailed data quality logs below:\n\n" + "\n".join(str(log) for log in unemailed_logs)
    html_text = format_logs_as_html(unemailed_logs)

    msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_text, "html"))

    try:
        server.sendmail(gmail_address, gmail_address, msg.as_string())
        return True
    except Exception as e:
        print(f"Email sending failed: {e}")
        return False


def send_email_with_retry(gmail_address, gmail_app_password, unemailed_logs,
                          cursor, conn, max_attempts=3):
    """
    Attempts to send email with retry logic:
    - Exponential backoff with jitter
    - Reconnects if connection is broken
    - Hard ceiling on attempts
    """
    
    attempt = 0
    server = None

    while attempt < max_attempts:
        try:
            if not server:
                server = connect_with_gmail(gmail_address, gmail_app_password)
                if not server:
                    raise smtplib.SMTPConnectError(421, "Unable to connect to Gmail server")

            if send_email(server, gmail_address, unemailed_logs):
                print("Email sent successfully.")
                mark_logs_as_emailed(cursor, unemailed_logs)
                conn.commit()
                try:
                    server.quit()
                except Exception:
                    pass
                return True
            else:
                raise smtplib.SMTPException("Transient send failure")

        except smtplib.SMTPException as e:  # simplified exception tuple
            attempt += 1
            if attempt >= max_attempts:
                print("Max retries reached. Email not sent.")
                if server:
                    try:
                        server.quit()
                    except Exception:
                        pass
                return False

            wait_time = (2 ** attempt) + random.uniform(0, 1)
            print(f"Attempt {attempt} failed: {e}. Retrying in {wait_time:.2f} seconds...")
            server = None  # force reconnect next loop
            time.sleep(wait_time)

    if server:
        try:
            server.quit()
        except Exception:
            pass
    return False



def mark_logs_as_emailed(cursor, unemailed_logs):
    log_ids = [log[0] for log in unemailed_logs]
    cursor.executemany("UPDATE dq_log SET emailed = TRUE WHERE log_id = ?", [(lid,) for lid in log_ids])


def main():
    gmail_address, gmail_app_password = get_gmail_credentials()
    conn = get_connection()
    cursor = conn.cursor()

    try:
        unemailed_logs = fetch_unemailed_logs(cursor)

        if unemailed_logs:
            success = send_email_with_retry(
                gmail_address,
                gmail_app_password,
                unemailed_logs,
                cursor,
                conn,
                max_attempts=3
            )
            if success:
                print("Alerts processed successfully.")
            else:
                print("Failed to send alerts after retries.")
        else:
            print("No unemailed logs found.")

    finally:
        # Always close resources, even if an exception was raised
        try:
            cursor.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
