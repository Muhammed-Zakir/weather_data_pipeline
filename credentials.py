from dotenv import load_dotenv
import os


def get_gmail_credentials():
    
    load_dotenv()  # Load environment variables from .env file
    
    gmail_address = os.environ["GMAIL_ADDRESS"]
    gmail_app_password = os.environ["GMAIL_APP_PASSWORD"]
    
    if not gmail_address or not gmail_app_password:
        raise ValueError("Gmail credentials are not set in the environment variables.")
    
    return gmail_address, gmail_app_password


if __name__ == "__main__":
    try:
        gmail_address, gmail_app_password = get_gmail_credentials()
        print("Gmail Address:", gmail_address)
    except ValueError as e:
        print(e)