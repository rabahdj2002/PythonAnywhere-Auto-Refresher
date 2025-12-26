import json
import time
import datetime
import os
import glob
import re
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# --- CONFIGURATION ---
WEBSITES_FILE = "websites.json"
PARAMS_FILE = "params.json"
LOG_DIR = "logs"

# --- LOGGING UTILITIES ---

def ensure_log_dir():
    """Creates the log directory if it does not exist."""
    if not os.path.exists(LOG_DIR):
        os.makedirs(LOG_DIR)

def cleanup_old_logs(days_to_keep=7):
    """
    Deletes log files older than a specific number of days.
    Parses the date directly from the filename (YYYY-MM-DD.log).
    """
    print(f"[SYSTEM] Checking for logs older than {days_to_keep} days...")
    
    today = datetime.date.today()
    cutoff_date = today - datetime.timedelta(days=days_to_keep)
    
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    deleted_count = 0
    
    for f in files:
        filename = os.path.basename(f)
        try:
            # Extract date from filename (assumes format YYYY-MM-DD.log)
            date_part = os.path.splitext(filename)[0]
            file_date = datetime.datetime.strptime(date_part, "%Y-%m-%d").date()
            
            if file_date < cutoff_date:
                os.remove(f)
                print(f"[SYSTEM] Deleted old log: {filename}")
                deleted_count += 1
        except ValueError:
            # Skip files that do not match the date pattern
            continue
        except Exception as e:
            print(f"[ERROR] Failed to delete {filename}: {e}")

    if deleted_count > 0:
        print(f"[SYSTEM] Cleanup complete. Removed {deleted_count} files.")

def log(message):
    """
    Writes a message to the console and to a daily log file.
    Format: [HH:MM:SS] Message
    """
    ensure_log_dir()
    now = datetime.datetime.now()
    timestamp_str = now.strftime("%H:%M:%S")
    date_str = now.strftime("%Y-%m-%d")
    
    full_line = f"[{timestamp_str}] {message}"
    print(full_line)
    
    log_file = os.path.join(LOG_DIR, f"{date_str}.log")
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(full_line + "\n")

# --- HELPER FUNCTIONS ---

def load_json(filename):
    """Loads JSON data from a file."""
    with open(filename, 'r') as f:
        return json.load(f)

def save_json(filename, data):
    """Saves dictionary data to a JSON file."""
    with open(filename, 'w') as f:
        json.dump(data, f, indent=4)

def parse_expiry_date(date_str):
    """Converts a string (YYYY-MM-DD) to a python date object."""
    return datetime.datetime.strptime(date_str, "%Y-%m-%d").date()

# --- CORE AUTOMATION LOGIC ---

def scrape_and_renew(username, password, headless=True):
    """
    Launches Chrome, logs in, clicks the renewal button, and scrapes the new date.
    Includes optimization for speed and headers to bypass 403 bot detection.
    """
    chrome_options = Options()
    
    # 1. Performance Optimization: 'eager' load strategy
    # Selenium will not wait for all images/css to finish loading before acting.
    chrome_options.page_load_strategy = 'eager'
    
    # 2. Performance Optimization: Block images
    prefs = {"profile.managed_default_content_settings.images": 2}
    chrome_options.add_experimental_option("prefs", prefs)

    # 3. Security: Anti-Bot Detection Settings (Bypasses 403 Forbidden)
    chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option('useAutomationExtension', False)
    
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    
    if headless:
        chrome_options.add_argument("--headless=new")

    driver = None
    new_expiry_date_str = None
    
    try:
        log(f"[{username}] Initializing Chrome driver...")
        driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=chrome_options)
        
        # Inject script to hide webdriver property (Critical for stealth)
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        })
        
        # Initialize explicit wait (10 seconds timeout)
        wait = WebDriverWait(driver, 10)

        log(f"[{username}] Logging in...")
        driver.get("https://www.pythonanywhere.com/login/")
        
        # Wait for username field to be interactable, then login
        wait.until(EC.element_to_be_clickable((By.ID, "id_auth-username"))).send_keys(username)
        driver.find_element(By.ID, "id_auth-password").send_keys(password)
        driver.find_element(By.ID, "id_next").click()
        
        log(f"[{username}] Navigating to dashboard...")
        driver.get(f"https://www.pythonanywhere.com/user/{username}/webapps/")

        # Attempt to click the renewal button
        try:
            # Look for button by value attribute OR text content
            renew_btn = wait.until(EC.presence_of_element_located(
                (By.XPATH, "//input[@value='Run until 3 months from today'] | //button[contains(text(), 'Run until 3 months')]")
            ))
            
            # Use JavaScript click to bypass potential UI overlays or animations
            driver.execute_script("arguments[0].click();", renew_btn)
            log(f"[{username}] Renewal button clicked successfully.")
            
        except Exception:
            log(f"[{username}] Renewal button not found (Site likely already active).")

        # Give the site a moment to update the text after the click
        time.sleep(2)
        
        # Attempt to scrape the new expiry date from the page body
        try:
            body_text = driver.find_element(By.TAG_NAME, "body").text
            # Regex to find date patterns like "Wednesday 17 June 2025"
            match = re.search(r"(\w+ \d{1,2} \w+ \d{4})", body_text)
            if match:
                raw_date = match.group(1)
                date_obj = datetime.datetime.strptime(raw_date, "%A %d %B %Y").date()
                new_expiry_date_str = date_obj.strftime("%Y-%m-%d")
                log(f"[{username}] Verified new expiry date: {new_expiry_date_str}")
        except Exception:
            pass

    except Exception as e:
        log(f"[{username}] Browser Error: {e}")
    finally:
        if driver:
            driver.quit()
        
    return new_expiry_date_str

def main():
    log("--- Service Started ---")
    
    while True:
        try:
            # Check for config files existence
            if not os.path.exists(PARAMS_FILE) or not os.path.exists(WEBSITES_FILE):
                log(f"[WARNING] Config files missing. Retrying in 10s...")
                time.sleep(10)
                continue

            # Load configuration
            params = load_json(PARAMS_FILE)
            websites = load_json(WEBSITES_FILE)
            
            threshold = params.get("threshold_days", 7)
            interval = params.get("loop_interval_seconds", 86400)
            is_headless = params.get("headless_mode", True)
            
            today = datetime.date.today()
            changes_made = False
            
            # Perform log cleanup
            cleanup_old_logs(days_to_keep=7)
            
            log(f"[INFO] Scanning {len(websites)} websites...")

            for site in websites:
                username = site['username']
                stored_date_str = site.get('expiry_date', "2000-01-01")
                
                should_renew = False
                
                try:
                    expiry_date = parse_expiry_date(stored_date_str)
                    days_left = (expiry_date - today).days
                    
                    if days_left < threshold:
                        log(f"[{username}] Expires in {days_left} days. Initiating renewal.")
                        should_renew = True
                    else:
                        log(f"[{username}] Status OK. Expires in {days_left} days.")
                except ValueError:
                    log(f"[{username}] Invalid date format. Forcing renewal.")
                    should_renew = True

                if should_renew:
                    new_date = scrape_and_renew(username, site['password'], headless=is_headless)
                    
                    if new_date:
                        site['expiry_date'] = new_date
                        changes_made = True
                        log(f"[{username}] Database updated.")
                    else:
                        log(f"[{username}] Failed to verify new date. Retrying next cycle.")

            # Save updates to JSON if any changes occurred
            if changes_made:
                log("[INFO] Saving updates to websites.json.")
                save_json(WEBSITES_FILE, websites)

            log(f"[INFO] Cycle complete. Sleeping for {interval} seconds...")
            time.sleep(interval)

        except Exception as e:
            log(f"[CRITICAL] Main Loop Error: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()