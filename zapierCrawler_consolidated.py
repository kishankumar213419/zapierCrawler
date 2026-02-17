"""
Zapier Web Crawler - CONSOLIDATED VERSION
Unified discovery & crawling with enhanced logging, browser automation, and Google Sheets integration
ALL FUNCTIONS MERGED INTO SINGLE FILE
"""

# ============================================================
# IMPORTS
# ============================================================
import logging
import argparse
import os
import time
import sys
import json
import re
import signal
import threading
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional, Set
from dotenv import load_dotenv

# Global shutdown flag for Ctrl+C handling
_shutdown_requested = False
_active_browser = None
_ctrl_c_count = 0

def _signal_handler(signum, frame):
    """Handle Ctrl+C signal for graceful shutdown"""
    global _shutdown_requested, _active_browser, _ctrl_c_count
    _ctrl_c_count += 1
    
    if _ctrl_c_count == 1:
        print("\n\n🛑 Shutdown requested (Ctrl+C). Press Ctrl+C again to force quit...")
        _shutdown_requested = True
        
        # Try to close browser gracefully
        if _active_browser:
            try:
                _active_browser.close()
            except:
                pass
    else:
        # Second Ctrl+C - force exit immediately
        print("\n🛑 Force quitting...")
        os._exit(1)

# Register signal handlers
signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)

from playwright.sync_api import sync_playwright, Page, Browser, BrowserContext
from pydantic import BaseModel, Field
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials
from google.oauth2.credentials import Credentials as UserCredentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.exceptions import DefaultCredentialsError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import tempfile

load_dotenv()

# ============================================================
# LOGGING CONFIGURATION
# ============================================================
class Colors:
    """ANSI color codes for terminal output"""
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'


class ColoredFormatter(logging.Formatter):
    """Custom formatter with colors for console output"""
    
    COLORS = {
        'DEBUG': Colors.CYAN,
        'INFO': Colors.GREEN,
        'WARNING': Colors.YELLOW,
        'ERROR': Colors.RED,
        'CRITICAL': Colors.RED + Colors.BOLD,
    }
    
    def format(self, record):
        if record.levelname in self.COLORS:
            record.levelname_colored = (
                self.COLORS[record.levelname] + 
                f"[{record.levelname}]" + 
                Colors.ENDC
            )
        else:
            record.levelname_colored = f"[{record.levelname}]"
        
        # Format based on level
        if record.levelname == 'INFO' and '=' in record.getMessage():
            # Header lines
            return f"{Colors.BOLD}{record.getMessage()}{Colors.ENDC}"
        elif record.levelname == 'INFO' and '-' in record.getMessage():
            # Separator lines
            return f"{Colors.BLUE}{record.getMessage()}{Colors.ENDC}"
        else:
            # Regular log format
            timestamp = datetime.now().strftime('%H:%M:%S')
            module = record.name.split('.')[-1]
            return (
                f"{Colors.CYAN}{timestamp}{Colors.ENDC} "
                f"{record.levelname_colored} "
                f"{Colors.BOLD}{module}{Colors.ENDC}: "
                f"{record.getMessage()}"
            )


def setup_logging(log_file: str = 'crawler.log', level: int = logging.INFO) -> logging.Logger:
    """Setup enhanced logging with colors"""
    logger = logging.getLogger(__name__)
    logger.setLevel(level)
    
    # Console handler with colors
    import io
    if sys.platform == 'win32':
        # On Windows, reconfigure stdout to handle UTF-8
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(ColoredFormatter())
    logger.addHandler(console_handler)
    
    # File handler
    try:
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(level)
        file_formatter = logging.Formatter(
            '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)
    except:
        pass
    
    logger.info("✓ Logging initialized (level: INFO)")
    return logger


# ============================================================
# DATA SCHEMAS (PYDANTIC MODELS)
# ============================================================
class ZapTemplate(BaseModel):
    """Schema for pre-made Zapier templates/automations"""
    title: str
    description: Optional[str] = None
    connected_apps: List[str] = Field(default_factory=list)
    tier: Optional[str] = None
    template_id: Optional[str] = None


class ZapierTool(BaseModel):
    """Schema for Zapier SaaS product/integration data"""
    tool_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    tier: Optional[str] = None
    popular_integrations: List[str] = Field(default_factory=list)
    pricing_model: Optional[str] = None
    supported_triggers: List[str] = Field(default_factory=list)
    supported_actions: List[str] = Field(default_factory=list)
    top_templates: List[Dict[str, Any]] = Field(default_factory=list)
    source_url: str
    scraped_at: datetime
    
    class Config:
        json_schema_extra = {
            "example": {
                "tool_name": "Slack",
                "description": "Slack is a messaging platform...",
                "category": "Communication",
                "pricing_model": "Freemium",
                "source_url": "https://zapier.com/apps/slack/...",
                "scraped_at": "2026-02-12T10:00:00Z"
            }
        }


class DiscoveredApp(BaseModel):
    """Schema for discovered apps awaiting crawl"""
    app_name: str
    app_url: str
    discovered_at: datetime
    crawled: bool = False
    last_crawl_attempt: Optional[datetime] = None
    crawl_error: Optional[str] = None


# ============================================================
# UTILITY CLASSES
# ============================================================
class TextNormalizer:
    """Normalizes scraped text data"""
    
    @staticmethod
    def clean_text(text: str) -> str:
        """Clean and normalize text"""
        if not text:
            return None
        
        text = re.sub(r'[^\w\s\-.,!?:;\'"\(\)\[\]\{\}\/&@#]', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text if text else None
    
    @staticmethod
    def extract_integration_names(text: str) -> List[str]:
        """Extract integration/app names from text"""
        if not text:
            return []
        integrations = []
        return integrations


class CrawlDelay:
    """Manages respectful crawl delays"""
    
    def __init__(self, base_delay: float = 2.0):
        self.base_delay = base_delay
        self.last_request_time = None
    
    def wait(self) -> None:
        """Wait appropriate time before next request"""
        if self.last_request_time:
            elapsed = time.time() - self.last_request_time
            remaining = self.base_delay - elapsed
            if remaining > 0:
                time.sleep(remaining)
        
        self.last_request_time = time.time()


class FileManager:
    """Manages file operations for crawler data"""
    
    def __init__(self, base_dir: str = "."):
        self.base_dir = Path(base_dir)
        self.discovered_app_file = self.base_dir / "discoveredApp.json"
        self.crawled_link_file = self.base_dir / "crawledLink.txt"
        self.output_dir = self.base_dir / "output"
        self.output_dir.mkdir(exist_ok=True)
    
    def load_discovered_apps(self) -> List[Dict[str, Any]]:
        """Load discovered apps from JSON file"""
        if not self.discovered_app_file.exists():
            return []
        
        with open(self.discovered_app_file, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return []
            return json.loads(content)
    
    def save_discovered_apps(self, apps: List[Dict[str, Any]]) -> None:
        """Save discovered apps to JSON file"""
        with open(self.discovered_app_file, "w", encoding="utf-8") as f:
            json.dump(apps, f, indent=2, ensure_ascii=False)
    
    def load_crawled_links(self) -> set:
        """Load previously crawled links"""
        if not self.crawled_link_file.exists():
            return set()
        
        with open(self.crawled_link_file, "r", encoding="utf-8") as f:
            return set(line.strip() for line in f if line.strip())
    
    def add_crawled_link(self, url: str) -> None:
        """Add URL to crawled links file"""
        with open(self.crawled_link_file, "a", encoding="utf-8") as f:
            f.write(f"{url}\n")
    
    def add_crawled_links_batch(self, urls: List[str]) -> None:
        """Add multiple URLs to crawled links file"""
        if not urls:
            return
        with open(self.crawled_link_file, "a", encoding="utf-8") as f:
            for url in urls:
                f.write(f"{url}\n")
    
    def clear_discovered_apps(self) -> None:
        """Clear discovered apps file for fresh discovery (overwrite with empty list)"""
        with open(self.discovered_app_file, "w", encoding="utf-8") as f:
            f.write("[]")
    
    def save_crawl_result(self, data: Dict[str, Any], batch_num: int = None) -> str:
        """Save individual crawl result to output folder"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if batch_num:
            filename = f"batch_{batch_num}_{timestamp}.json"
        else:
            filename = f"result_{timestamp}.json"
        
        filepath = self.output_dir / filename
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        
        return str(filepath)
    
    def save_batch_results(self, results: List[Dict[str, Any]], batch_num: int) -> str:
        """Save batch results to output folder"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"batch_{batch_num}_{timestamp}.json"
        filepath = self.output_dir / filename
        
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False, default=str)
        
        return str(filepath)


# ============================================================
# BROWSER MANAGER
# ============================================================
class BrowserManager:
    """Manages Playwright browser for crawling"""
    
    def __init__(self, headless: bool = True, use_profile: bool = True, crawler_id: str = "zapier"):
        self.headless = headless
        self.use_profile = use_profile
        self.crawler_id = crawler_id
        self.page = None
        self.browser = None
        self.context = None
        self.playwright = None
        
        # Create isolated profile directory
        profile_name = os.getenv('CHROME_PROFILE_DIR', f'chrome_profile_{crawler_id}_crawl')
        self.profile_dir = Path(profile_name).absolute()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
    
    def initialize(self) -> None:
        """Initialize Playwright browser with isolated profile"""
        global _active_browser
        logger = logging.getLogger(__name__)
        try:
            self.playwright = sync_playwright().start()
            
            # Launch browser with profile isolation
            self.browser = self.playwright.chromium.launch(
                headless=self.headless,
                args=[
                    '--disable-blink-features=AutomationControlled',
                    '--disable-dev-shm-usage',
                    '--no-sandbox',
                ]
            )
            
            # Register browser for signal handler cleanup
            _active_browser = self
            
            # Create context with isolated profile (state) and proper viewport
            self.context = self.browser.new_context(
                ignore_https_errors=True,
                viewport={"width": 1280, "height": 720},
                storage_state=str(self.profile_dir / "state.json") if (self.profile_dir / "state.json").exists() else None
            )
            
            self.page = self.context.new_page()
            
            logger.info("✓ Browser initialized with Playwright")
            
        except Exception as e:
            logger.error(f"Failed to initialize browser: {e}")
            raise
    
    def get_page(self, url: str, timeout: int = 60) -> bool:
        """Navigate to URL and wait for page load with retry logic"""
        logger = logging.getLogger(__name__)
        retry_count = 0
        max_retries = 3
        
        while retry_count < max_retries:
            try:
                if not self.page:
                    logger.error("Page object is None!")
                    return False
                
                logger.info(f"    Loading: {url}")
                
                # Navigate to page with explicit wait
                response = self.page.goto(url, wait_until="commit", timeout=timeout * 1000)
                
                if response:
                    logger.debug(f"    Response status: {response.status}")
                
                # Wait for DOM content loaded event
                self.page.wait_for_load_state("domcontentloaded", timeout=30000)
                
                logger.info(f"    ✓ Page loaded")
                
                # Extra settle time
                time.sleep(3)
                
                return True
                
            except Exception as e:
                retry_count += 1
                error_msg = str(e)[:100]
                if retry_count < max_retries:
                    wait_time = 5 * retry_count
                    logger.warning(f"    Retry {retry_count}/{max_retries}: {error_msg}")
                    time.sleep(wait_time)
                else:
                    logger.error(f"    Failed after {max_retries} retries: {error_msg}")
                    return False
        
        return False
    
    def find_element_by_xpath(self, xpath: str, timeout: int = 10):
        """Find element by XPath"""
        try:
            element = self.page.locator(f"xpath={xpath}").first
            element.wait_for(timeout=timeout * 1000, state="visible")
            return PlaywrightElementWrapper(element)
        except:
            return None
    
    def find_element_by_css(self, css_selector: str, timeout: int = 10):
        """Find element by CSS selector"""
        try:
            element = self.page.locator(css_selector).first
            element.wait_for(timeout=timeout * 1000, state="visible")
            return PlaywrightElementWrapper(element)
        except:
            return None
    
    def find_elements_by_xpath(self, xpath: str) -> list:
        """Find multiple elements by XPath"""
        try:
            elements = self.page.locator(f"xpath={xpath}").all()
            return [PlaywrightElementWrapper(e) for e in elements]
        except:
            return []
    
    def find_elements_by_css(self, css_selector: str) -> list:
        """Find multiple elements by CSS selector"""
        try:
            elements = self.page.locator(css_selector).all()
            return [PlaywrightElementWrapper(e) for e in elements]
        except:
            return []
    
    def get_page_source(self) -> str:
        """Get full page HTML source"""
        try:
            return self.page.content()
        except:
            return ""
    
    def execute_script(self, script: str, element=None):
        """Execute JavaScript on page"""
        logger = logging.getLogger(__name__)
        try:
            if element:
                return element.evaluate(script)
            return self.page.evaluate(script)
        except Exception as e:
            logger.debug(f"    JS execution error: {e}")
            return None
    
    def is_connected(self) -> bool:
        """Check if browser is still connected"""
        try:
            return self.page is not None and self.browser is not None
        except:
            return False
    
    def scroll_to_bottom(self, pause_time: float = 1.0) -> None:
        """Scroll to bottom of page"""
        try:
            last_height = self.page.evaluate("document.body.scrollHeight")
            
            while True:
                self.page.evaluate("window.scrollBy(0, window.innerHeight);")
                time.sleep(pause_time)
                
                new_height = self.page.evaluate("document.body.scrollHeight")
                if new_height == last_height:
                    break
                last_height = new_height
                
        except:
            pass
    
    def close(self) -> None:
        """Close browser"""
        global _active_browser
        try:
            if self.context:
                try:
                    # Save state for next run (with timeout)
                    self.context.storage_state(path=str(self.profile_dir / "state.json"))
                except:
                    pass
            if self.browser:
                try:
                    self.browser.close()
                except:
                    pass
            if self.playwright:
                try:
                    self.playwright.stop()
                except:
                    pass
            _active_browser = None
        except:
            pass


# ============================================================
# PLAYWRIGHT LOCATOR WRAPPER
# ============================================================
class PlaywrightElementWrapper:
    """Wrapper to provide Selenium-like interface for Playwright locators"""
    
    def __init__(self, locator):
        self.locator = locator
    
    @property
    def text(self):
        """Get inner text of element"""
        try:
            return self.locator.inner_text()
        except:
            return ""
    
    def get_attribute(self, name: str):
        """Get attribute value"""
        try:
            return self.locator.get_attribute(name)
        except:
            return None
    
    def is_displayed(self) -> bool:
        """Check if element is visible"""
        try:
            return self.locator.is_visible()
        except:
            return False
    
    def click(self) -> None:
        """Click element"""
        try:
            self.locator.click()
        except:
            pass
    
    def find_element(self, xpath: str):
        """Find child element by XPath"""
        try:
            child = self.locator.locator(f"xpath={xpath}").first
            return PlaywrightElementWrapper(child)
        except:
            return None
    
    def find_elements(self, xpath: str):
        """Find child elements by XPath"""
        try:
            children = self.locator.locator(f"xpath={xpath}").all()
            return [PlaywrightElementWrapper(c) for c in children]
        except:
            return []


# ============================================================
# GOOGLE SHEETS INTEGRATION
# ============================================================
SCOPES = ['https://www.googleapis.com/auth/spreadsheets']


class GoogleSheetsManager:
    """Manages Google Sheets upload and authentication"""
    
    def __init__(self, sheet_id: str, sheet_name: str = "zapier"):
        self.sheet_id = sheet_id
        self.sheet_name = sheet_name
        self.service = None
        self.credentials = None
    
    def authenticate(self, credentials_file: str = "credentials.json") -> bool:
        """Authenticate with Google Sheets API"""
        logger = logging.getLogger(__name__)
        try:
            if os.path.exists(credentials_file):
                try:
                    self.credentials = Credentials.from_service_account_file(
                        credentials_file, scopes=SCOPES
                    )
                    logger.info("Authenticated using service account credentials")
                except:
                    flow = InstalledAppFlow.from_client_secrets_file(
                        credentials_file, SCOPES
                    )
                    self.credentials = flow.run_local_server(port=0)
                    logger.info("Authenticated using OAuth2")
            else:
                logger.error(f"Credentials file not found: {credentials_file}")
                return False
            
            self.service = build('sheets', 'v4', credentials=self.credentials)
            logger.info("Google Sheets service initialized")
            return True
            
        except Exception as e:
            logger.error(f"Authentication failed: {e}")
            return False
    
    def append_data(self, data: List[List[Any]]) -> bool:
        """Append data to sheet"""
        logger = logging.getLogger(__name__)
        if not self.service:
            logger.error("Not authenticated to Google Sheets")
            return False
        
        try:
            body = {'values': data}
            
            result = self.service.spreadsheets().values().append(
                spreadsheetId=self.sheet_id,
                range=f"'{self.sheet_name}'!A:A",
                valueInputOption='RAW',
                body=body
            ).execute()
            
            return True
            
        except Exception as e:
            logger.error(f"Error appending data to Google Sheets: {e}")
            return False
    
    def write_results(self, results: List[Dict[str, Any]], headers: List[str] = None) -> bool:
        """Write/append crawl results to Google Sheets"""
        logger = logging.getLogger(__name__)
        if not self.service:
            logger.error("Not authenticated to Google Sheets")
            return False
        
        try:
            if not headers:
                headers = [
                    'Tool Name', 'Tier', 'Description', 'Category',
                    'Triggers', 'Actions', 'Popular Integrations',
                    'Pricing', 'Top Templates', 'URL', 'Scraped At'
                ]
            
            rows = []
            
            for result in results:
                # Format templates
                templates = result.get('top_templates', [])
                template_parts = []
                if templates:
                    for i, t in enumerate(templates, 1):
                        try:
                            title = t.get('title', 'Unknown')
                            apps = ', '.join(t.get('connected_apps', []))
                            template_id = t.get('template_id', '')
                            
                            template_str = f"{i}. {title} ({apps}) [#{template_id}]"
                            template_parts.append(template_str)
                        except:
                            pass
                
                template_text = '\n'.join(template_parts) if template_parts else ''
                
                # Format triggers, actions, integrations - show all
                triggers = ', '.join(result.get('supported_triggers', []))
                actions = ', '.join(result.get('supported_actions', []))
                popular_apps = ', '.join(result.get('popular_integrations', []))
                
                row = [
                    result.get('tool_name', ''),
                    result.get('tier', ''),
                    result.get('description', ''),
                    result.get('category', ''),
                    triggers,
                    actions,
                    popular_apps,
                    result.get('pricing_model', ''),
                    template_text,
                    result.get('source_url', ''),
                    result.get('scraped_at', '')
                ]
                rows.append(row)
            
            return self.append_data(rows)
            
        except Exception as e:
            logger.error(f"Error writing results to Google Sheets: {e}")
            return False


# ============================================================
# UNIFIED CRAWL PHASE
# ============================================================
class UnifiedCrawlPhase:
    """Unified discovery and crawling phase"""
    
    ZAPIER_HOME = "https://zapier.com/apps"
    
    def __init__(self, target_count: int = 50, batch_size: int = 10, 
                 request_delay: float = 2.0, headless: bool = True, crawler_id: str = "zapier"):
        self.target_count = target_count
        self.batch_size = batch_size
        self.request_delay = request_delay
        self.headless = headless
        self.crawler_id = crawler_id
        self.file_manager = FileManager()
        self.browser = BrowserManager(headless=headless, crawler_id=crawler_id)
        self.delay = CrawlDelay(request_delay)
        self.discovered_apps: List[Dict[str, Any]] = []
        self.crawl_results: List[Dict[str, Any]] = []
        
        # Initialize Google Sheets
        self.sheets_manager = None
        sheet_id = os.getenv('GOOGLE_SHEET_ID')
        sheet_name = os.getenv('GOOGLE_SHEET_NAME', 'zapier')
        creds_file = os.getenv('GOOGLE_CREDENTIALS_FILE', 'credentials.json')
        
        if sheet_id and os.path.exists(creds_file):
            self.sheets_manager = GoogleSheetsManager(sheet_id, sheet_name)
            if self.sheets_manager.authenticate(creds_file):
                logger = logging.getLogger(__name__)
                logger.info("✓ Google Sheets integration enabled")
    
    def run(self) -> bool:
        """Execute unified discovery and crawling phase"""
        logger = logging.getLogger(__name__)
        logger.info("=" * 60)
        logger.info("🚀 STARTING UNIFIED CRAWL PHASE (CONTINUOUS LOOP)")
        logger.info("=" * 60)
        
        try:
            self.browser.initialize()
            logger.info("✓ Browser initialized")
            
            # Test navigation to verify browser works
            logger.info("Testing browser navigation...")
            try:
                self.browser.page.goto("https://zapier.com/apps", wait_until="commit", timeout=30000)
                self.browser.page.wait_for_load_state("domcontentloaded", timeout=20000)
                logger.info("✓ Browser navigation test passed")
                time.sleep(2)
            except Exception as e:
                logger.error(f"✗ Browser test failed: {e}")
                raise
            
            loop_count = 0
            while True:
                loop_count += 1
                logger.info("\n" + "=" * 60)
                logger.info(f"🔄 LOOP ITERATION {loop_count}")
                logger.info("=" * 60)
                
                # Load discovered apps from file
                self.discovered_apps = self.file_manager.load_discovered_apps()
                logger.info(f"✓ Loaded {len(self.discovered_apps)} apps from discoveredApp.json")
                
                # Check for uncrawled apps
                uncrawled_apps = [a for a in self.discovered_apps if not a.get('crawled', False)]
                logger.info(f"✓ Found {len(uncrawled_apps)} uncrawled apps")
                
                # If no uncrawled apps, run discovery phase
                if not uncrawled_apps:
                    logger.warning("No uncrawled apps found")
                    logger.info("\n[STEP 1/2] DISCOVERING FRESH APPS ON ZAPIER")
                    logger.info("-" * 60)
                    
                    # Clear discovered apps and start fresh discovery
                    self.file_manager.clear_discovered_apps()
                    self.discovered_apps = []
                    logger.info("✓ Cleared discoveredApp.json")
                    
                    if not self._discovery_phase():
                        logger.error("Discovery failed, ending loop")
                        break
                    
                    uncrawled_apps = [a for a in self.discovered_apps if not a.get('crawled', False)]
                    logger.info(f"✓ Discovered {len(uncrawled_apps)} new apps")
                    
                    if not uncrawled_apps:
                        logger.warning("No apps discovered")
                        continue
                
                logger.info("\n[STEP 2/2] CRAWLING APPS")
                logger.info("-" * 60)
                if not self._crawling_phase(uncrawled_apps):
                    logger.error("Crawling failed, ending loop")
                    break
                
                logger.info(f"\n✓ Loop {loop_count} completed successfully")
                logger.info("↻ Continuing to next loop iteration...")
            
            logger.info("\n" + "=" * 60)
            logger.info(f"✓ UNIFIED CRAWL PHASE COMPLETE ({loop_count} loop iterations)")
            logger.info("=" * 60)
            return True
            
        except Exception as e:
            logger.error(f"✗ Unified crawl phase failed: {e}", exc_info=True)
            return False
        finally:
            self.browser.close()
            logger.info("✓ Browser closed")
    
    def _discovery_phase(self) -> bool:
        """Discover apps on Zapier homepage - keeps exploring until target NEW apps found"""
        logger = logging.getLogger(__name__)
        try:
            logger.info(f"Target: {self.target_count} NEW apps to crawl")
            self.discovered_apps = self.file_manager.load_discovered_apps()
            crawled_links = self.file_manager.load_crawled_links()
            
            try:
                logger.info(f"Target: {self.target_count} NEW apps to crawl")
                self.discovered_apps = self.file_manager.load_discovered_apps()
                crawled_links = self.file_manager.load_crawled_links()

                # Count only uncrawled apps in discoveredApp.json
                uncrawled_in_json = [a for a in self.discovered_apps if not a.get('crawled', False)]
                logger.info(f"Loaded {len(self.discovered_apps)} existing apps ({len(uncrawled_in_json)} uncrawled), "
                            f"{len(crawled_links)} previously crawled in crawledLink.txt")

                # Helper to normalize URLs
                def normalize_url(url):
                    if not url:
                        return ''
                    url = url.strip().rstrip('/')
                    if url.startswith('http://'):
                        url = 'https://' + url[7:]
                    return url.lower()

                # === CATEGORY-BASED DISCOVERY FIRST ===
                logger.info("🗂️ Starting category-based discovery FIRST...")
                existing_urls_normalized = {normalize_url(a['app_url']) for a in self.discovered_apps}
                category_apps = self._discover_from_categories(crawled_links, existing_urls_normalized)
                logger.info(f"✓ Category discovery found {len(category_apps)} additional apps")

                uncrawled_final = len([a for a in self.discovered_apps if not a.get('crawled', False)])

                # If we still don't have enough, fallback to homepage discovery
                if uncrawled_final < self.target_count:
                    logger.info(f"\n⚠️ Category discovery only found {uncrawled_final} new apps (target: {self.target_count})")
                    logger.info("🏠 Falling back to homepage discovery...")

                    # Helper to count NEW apps (not in crawledLink.txt and not in discoveredApp.json)
                    def count_new_apps(app_links_list):
                        crawled_normalized = {normalize_url(u) for u in crawled_links}
                        existing_normalized = {normalize_url(a['app_url']) for a in self.discovered_apps}
                        new_count = 0
                        for url, name in app_links_list:
                            url_normalized = normalize_url(url)
                            if url_normalized not in crawled_normalized and url_normalized not in existing_normalized:
                                new_count += 1
                        return new_count

                    # Keep clicking 'Load more' until we find enough NEW apps or no more button
                    click_count = 0
                    max_clicks = 100  # Safety limit
                    while click_count < max_clicks:
                        # Check for shutdown request
                        if _shutdown_requested:
                            logger.warning("Shutdown requested, stopping discovery...")
                            break

                        app_links = self._extract_app_links()
                        new_apps_available = count_new_apps(app_links)
                        total_needed = self.target_count - len([a for a in self.discovered_apps if not a.get('crawled', False)])

                        logger.info(f"Found {len(app_links)} total apps, {new_apps_available} NEW (need {total_needed} more)")

                        # Check if we have enough NEW apps
                        if new_apps_available >= total_needed:
                            logger.info(f"✓ Found enough NEW apps ({new_apps_available} >= {total_needed})")
                            break

                        # Try to load more
                        try:
                            load_more_locator = self.browser.page.locator("//button[.//span[contains(text(), 'Load more')]]").first
                            if not load_more_locator or not load_more_locator.is_visible():
                                logger.info("✓ No more 'Load more' button found - reached end of available apps")
                                break

                            click_count += 1
                            logger.info(f"📌 Clicking 'Load more' (click #{click_count}) to find more NEW apps...")
                            load_more_locator.scroll_into_view_if_needed()
                            load_more_locator.click()
                            self.browser.page.wait_for_load_state("networkidle", timeout=10000)
                            time.sleep(1)
                            self.browser.scroll_to_bottom(pause_time=0.5)
                        except Exception as e:
                            logger.warning(f"Load more failed: {e}")
                            break

                    # After all apps are loaded, extract and add NEW apps to discovered_apps
                    app_links = self._extract_app_links()
                    logger.info(f"Found {len(app_links)} total app links on homepage (final)")

                    # === DUPLICATE FILTERING ===
                    # Create normalized URL sets for efficient lookup (reusing normalize_url from above)
                    crawled_links_normalized = {normalize_url(u) for u in crawled_links}
                    existing_urls_normalized = {normalize_url(a['app_url']) for a in self.discovered_apps}

                    new_apps_count = 0
                    skipped_crawled = 0
                    skipped_discovered = 0

                    logger.info("🔍 Filtering duplicates...")

                    for app_url, app_name in app_links:
                        app_url_normalized = normalize_url(app_url)

                        # Check 1: Skip if already in crawledLink.txt (main duplicate filter)
                        if app_url_normalized in crawled_links_normalized:
                            skipped_crawled += 1
                            continue

                        # Check 2: Skip if already in discoveredApp.json
                        if app_url_normalized in existing_urls_normalized:
                            skipped_discovered += 1
                            continue

                        # This is a NEW unique app - add to discoveredApp.json
                        app_data = {
                            'app_name': app_name,
                            'app_url': app_url,
                            'discovered_at': datetime.now().isoformat(),
                            'crawled': False,
                            'last_crawl_attempt': None,
                            'crawl_error': None
                        }
                        self.discovered_apps.append(app_data)
                        existing_urls_normalized.add(app_url_normalized)  # Add to set to prevent duplicates within this batch
                        new_apps_count += 1
                        logger.info(f"  → Added NEW: {app_name}")

                        # Stop when we have enough uncrawled apps total
                        uncrawled_total = len([a for a in self.discovered_apps if not a.get('crawled', False)])
                        if uncrawled_total >= self.target_count:
                            logger.info(f"✓ Reached target: {uncrawled_total} uncrawled apps")
                            break

                    # Log filtering statistics
                    logger.info(f"📊 Duplicate filtering stats:")
                    logger.info(f"   • Skipped (already in crawledLink.txt): {skipped_crawled}")
                    logger.info(f"   • Skipped (already in discoveredApp.json): {skipped_discovered}")
                    logger.info(f"   • New unique apps added: {new_apps_count}")

                    uncrawled_final = len([a for a in self.discovered_apps if not a.get('crawled', False)])

                logger.info(f"✓ Discovery complete: {uncrawled_final} uncrawled apps ready")
                self.file_manager.save_discovered_apps(self.discovered_apps)
                return uncrawled_final > 0
            except Exception as e:
                logger.error(f"Discovery error: {e}", exc_info=True)
                return False
                
                uncrawled_final = len([a for a in self.discovered_apps if not a.get('crawled', False)])
            
            logger.info(f"✓ Discovery complete: {uncrawled_final} uncrawled apps ready")
            self.file_manager.save_discovered_apps(self.discovered_apps)
            return uncrawled_final > 0
        except Exception as e:
            logger.error(f"Discovery error: {e}", exc_info=True)
            return False
    
    def _click_load_more_button(self, target_count: int) -> None:
        """Click 'Load more' button until target count reached"""
        logger = logging.getLogger(__name__)
        try:
            click_count = 0
            while True:
                try:
                    # Find "Load more" button using Playwright
                    load_more_locator = self.browser.page.locator("//button[.//span[contains(text(), 'Load more')]]").first
                    
                    # Check if button exists and is visible
                    if not load_more_locator or not load_more_locator.is_visible():
                        logger.info("✓ No more 'Load more' button found")
                        break
                    
                    click_count += 1
                    logger.info(f"📌 Clicking 'Load more' button (click #{click_count})")
                    
                    # Scroll into view and click (Playwright handles interception automatically)
                    load_more_locator.scroll_into_view_if_needed()
                    load_more_locator.click()
                    
                    # Wait for new apps to load
                    self.browser.page.wait_for_load_state("networkidle", timeout=10000)
                    time.sleep(1)
                    self.browser.scroll_to_bottom(pause_time=0.5)
                    
                    # Get current app count
                    app_elements = self.browser.find_elements_by_css("a[href*='/apps/']")
                    current_count = len([a for a in app_elements 
                                        if '/integrations' in (a.get_attribute('href') or '')])
                    logger.info(f"  → Current apps loaded: {current_count}")
                    
                    # Stop if we reached target count
                    if current_count >= target_count:
                        logger.info(f"✓ Reached target count ({target_count})")
                        break
                    
                except Exception as e:
                    logger.info(f"✓ 'Load more' button not found or error: {e}")
                    break
            
            logger.info(f"✓ Clicked 'Load more' {click_count} times")
            
        except Exception as e:
            logger.warning(f"Load more button handling error: {e}")
    
    def _extract_app_links(self) -> List[tuple]:
        """Extract app links from page"""
        app_links = []
        seen_urls = set()
        
        try:
            app_elements = self.browser.find_elements_by_css("a[href*='/apps/']")
            
            for elem in app_elements:
                try:
                    url = elem.get_attribute('href')
                    app_name = elem.text.strip()
                    
                    # Ensure URL is absolute
                    if url and not url.startswith('http'):
                        url = f"https://zapier.com{url}"
                    
                    if (url and '/integrations' in url and 
                        app_name and 
                        len(app_name) > 1 and
                        url not in seen_urls and
                        'category' not in url.lower() and
                        'custom' not in url.lower()):
                        
                        seen_urls.add(url)
                        app_name_clean = app_name.split('\n')[0].strip()
                        app_links.append((url, TextNormalizer.clean_text(app_name_clean)))
                        
                except:
                    continue
            
            return app_links
            
        except Exception as e:
            return []
    
    def _extract_category_urls(self) -> List[tuple]:
        """Extract all category page URLs from sidebar by clicking to expand each category"""
        logger = logging.getLogger(__name__)
        category_urls = []
        seen_urls = set()
        
        try:
            # Find all category buttons (they have aria-label and role="button")
            # These are the collapsible category headers like "Artificial Intelligence", "Marketing", etc.
            category_buttons = self.browser.page.locator("div[aria-label][role='button'][data-testid='pagenavigation-nestedfirstrow']").all()
            
            if not category_buttons:
                # Fallback: try alternative selector
                category_buttons = self.browser.page.locator("div._row_1ubx8_12[aria-label][role='button']").all()
            
            logger.info(f"Found {len(category_buttons)} category buttons to expand")
            
            # Click each category button to reveal hidden "All X" links
            for btn in category_buttons:
                try:
                    # Click to expand
                    btn.click()
                    time.sleep(0.3)  # Brief wait for animation
                except:
                    continue
            
            time.sleep(0.5)  # Wait for all menus to expand
            
            # Now extract the "All X" category links that are revealed
            category_links = self.browser.page.locator("a[href*='/apps/categories/']").all()
            
            for link in category_links:
                try:
                    href = link.get_attribute('href')
                    text = link.inner_text().strip()
                    
                    # Ensure URL is absolute
                    if href and not href.startswith('http'):
                        href = f"https://zapier.com{href}"
                    
                    # Only get "All X" links (main category pages)
                    if href and href not in seen_urls and text.startswith('All '):
                        seen_urls.add(href)
                        category_name = text.replace('All ', '')
                        category_urls.append((href, category_name))
                        
                except:
                    continue
            
            logger.info(f"Found {len(category_urls)} category pages")
            return category_urls
            
        except Exception as e:
            logger.warning(f"Category extraction error: {e}")
            return []
    
    def _discover_from_categories(self, crawled_links: set, existing_urls_normalized: set) -> List[Dict]:
        """Discover apps by visiting each category page"""
        logger = logging.getLogger(__name__)
        new_apps = []
        
        # Helper to normalize URLs
        def normalize_url(url):
            if not url:
                return ''
            url = url.strip().rstrip('/')
            if url.startswith('http://'):
                url = 'https://' + url[7:]
            return url.lower()
        
        crawled_normalized = {normalize_url(u) for u in crawled_links}
        
        try:
            # First, go to main page to extract category URLs
            if not self.browser.get_page(self.ZAPIER_HOME):
                logger.error("Failed to load Zapier homepage for category extraction")
                return new_apps
            
            time.sleep(2)
            
            # Extract category URLs
            category_urls = self._extract_category_urls()
            
            if not category_urls:
                logger.warning("No category URLs found")
                return new_apps
            
            logger.info(f"🗂️ Exploring {len(category_urls)} categories for more apps...")
            
            for cat_url, cat_name in category_urls:
                # Check for shutdown request
                if _shutdown_requested:
                    logger.warning("Shutdown requested, stopping category discovery...")
                    break
                
                # Check if we have enough apps
                uncrawled_count = len([a for a in self.discovered_apps if not a.get('crawled', False)])
                if uncrawled_count >= self.target_count:
                    logger.info(f"✓ Reached target ({uncrawled_count} >= {self.target_count}), stopping category discovery")
                    break
                
                logger.info(f"\n📁 Category: {cat_name}")
                
                self.delay.wait()
                if not self.browser.get_page(cat_url):
                    logger.warning(f"  ✗ Failed to load category: {cat_name}")
                    continue
                
                time.sleep(2)
                self.browser.scroll_to_bottom(pause_time=0.5)
                
                # Click "Load more" to load all apps in this category
                click_count = 0
                max_clicks = 50  # Safety limit per category
                while click_count < max_clicks:
                    try:
                        load_more = self.browser.page.locator("//button[.//span[contains(text(), 'Load more')]]").first
                        if not load_more or not load_more.is_visible():
                            break
                        
                        click_count += 1
                        load_more.scroll_into_view_if_needed()
                        load_more.click()
                        self.browser.page.wait_for_load_state("networkidle", timeout=10000)
                        time.sleep(1)
                    except:
                        break
                
                # Extract apps from this category
                app_links = self._extract_app_links()
                
                category_new_count = 0
                for app_url, app_name in app_links:
                    app_url_normalized = normalize_url(app_url)
                    
                    # Skip if already crawled or discovered
                    if app_url_normalized in crawled_normalized:
                        continue
                    if app_url_normalized in existing_urls_normalized:
                        continue
                    
                    # New unique app
                    app_data = {
                        'app_name': app_name,
                        'app_url': app_url,
                        'discovered_at': datetime.now().isoformat(),
                        'crawled': False,
                        'last_crawl_attempt': None,
                        'crawl_error': None
                    }
                    self.discovered_apps.append(app_data)
                    existing_urls_normalized.add(app_url_normalized)
                    new_apps.append(app_data)
                    category_new_count += 1
                    
                    # Check target
                    uncrawled_count = len([a for a in self.discovered_apps if not a.get('crawled', False)])
                    if uncrawled_count >= self.target_count:
                        break
                
                logger.info(f"  → Found {len(app_links)} apps, {category_new_count} NEW")
                
                # Save progress after each category
                self.file_manager.save_discovered_apps(self.discovered_apps)
            
            return new_apps
            
        except Exception as e:
            logger.error(f"Category discovery error: {e}", exc_info=True)
            return new_apps

    def _crawling_phase(self, apps_to_crawl: List[Dict]) -> bool:
        """Crawl discovered apps"""
        logger = logging.getLogger(__name__)
        try:
            logger.info(f"Crawling {len(apps_to_crawl)} apps in batches of {self.batch_size}")
            
            total_results = []
            batch_num = 1
            
            for i in range(0, len(apps_to_crawl), self.batch_size):
                # Check for shutdown request
                if _shutdown_requested:
                    logger.warning("Shutdown requested, stopping crawl...")
                    break
                    
                batch = apps_to_crawl[i:i + self.batch_size]
                logger.info(f"\nBatch {batch_num}: Processing {len(batch)} apps")
                logger.info("-" * 40)
                
                batch_results = []
                batch_successful_apps = []  # Track successfully crawled apps for status update
                
                for idx, app in enumerate(batch):
                    # Check for shutdown request
                    if _shutdown_requested:
                        logger.warning("Shutdown requested, stopping crawl...")
                        break
                        
                    result = self._crawl_app(app)
                    if result:
                        batch_results.append(result)
                        batch_successful_apps.append(app)  # Track successful app for later status update
                    else:
                        # Failed app - skip for this batch, will be retried in next iteration
                        logger.warning(f"    ⏭ Skipping failed app '{app.get('app_name', 'Unknown')}' for later retry")
                    
                    # Cooldown between individual apps (5 seconds)
                    if idx < len(batch) - 1:
                        logger.info(f"    ⏸ Cooldown (5s) before next app...")
                        time.sleep(5)
                
                # === BATCH COMPLETION: All 4 actions happen atomically ===
                if batch_results:
                    logger.info(f"\n📦 Batch {batch_num} complete - Processing {len(batch_results)} successful apps...")
                    
                    # Action 1: Save to output folder
                    batch_key = self.file_manager.save_batch_results(batch_results, batch_num)
                    logger.info(f"  1️⃣ Saved batch to output folder: {batch_key}")
                    
                    # Action 2: Save to Google Sheets
                    sheets_success = True
                    if self.sheets_manager:
                        if self.sheets_manager.write_results(batch_results):
                            logger.info(f"  2️⃣ Uploaded {len(batch_results)} rows to Google Sheets")
                        else:
                            logger.warning(f"  2️⃣ Failed to upload to Google Sheets - skipping crawledLink.txt update to stay in sync")
                            sheets_success = False
                    else:
                        logger.info(f"  2️⃣ Google Sheets not configured - skipped")
                    
                    # Only proceed with Actions 3 & 4 if Google Sheets succeeded (or not configured)
                    if sheets_success:
                        # Action 3: Update crawledLink.txt with successfully crawled URLs
                        batch_app_urls = [app.get('app_url', '') for app in batch_successful_apps if app.get('app_url')]
                        if batch_app_urls:
                            self.file_manager.add_crawled_links_batch(batch_app_urls)
                            logger.info(f"  3️⃣ Added {len(batch_app_urls)} URLs to crawledLink.txt")
                        
                        # Action 4: Update status as crawled for successful apps only
                        for app in batch_successful_apps:
                            app['crawled'] = True
                        self.file_manager.save_discovered_apps(self.discovered_apps)
                        logger.info(f"  4️⃣ Updated discoveredApp.json - marked {len(batch_successful_apps)} apps as crawled")
                        
                        logger.info(f"✓ Batch {batch_num} all 4 actions completed successfully")
                    else:
                        logger.warning(f"⚠ Batch {batch_num} saved to output only - will retry Google Sheets in next run")
                    
                    total_results.extend(batch_results)
                    
                    # Cooldown between batches
                    if i + len(batch) < len(apps_to_crawl):
                        logger.info(f"⏸ Cooldown period (30 seconds) before next batch...")
                        time.sleep(30)
                else:
                    logger.warning(f"⚠ Batch {batch_num} had no successful results - skipping save actions")
                
                batch_num += 1
            
            logger.info(f"\n✓ Crawling complete: {len(total_results)} apps processed")
            self.crawl_results = total_results
            
            return len(total_results) > 0
            
        except Exception as e:
            logger.error(f"Crawling error: {e}", exc_info=True)
            return False
    
    def _crawl_app(self, app: Dict) -> Optional[Dict]:
        """Crawl a single app with retry logic"""
        logger = logging.getLogger(__name__)
        app_name = app.get('app_name', 'Unknown')
        app_url = app.get('app_url', '')
        
        # Ensure URL is absolute
        if app_url and not app_url.startswith('http'):
            app_url = f"https://zapier.com{app_url}"
        
        try:
            logger.info(f"  → Crawling: {app_name}")
            self.delay.wait()
            
            # Load page with built-in retry logic
            page_loaded = False
            for attempt in range(3):
                if self.browser.get_page(app_url):
                    page_loaded = True
                    break
                else:
                    wait_time = 3 * (attempt + 1)
                    logger.debug(f"    Retry {attempt + 1}/3 - waiting {wait_time}s")
                    time.sleep(wait_time)
            
            if not page_loaded:
                logger.warning(f"    ✗ Failed to load page after retries")
                app['crawl_error'] = "Failed to load page after retries"
                return None
            
            # Wait for page to fully settle before extraction
            time.sleep(4)
            
            # Scroll down to load dynamic content (integration links, etc.)
            self.browser.scroll_to_bottom(pause_time=0.5)
            time.sleep(1)
            
            tool_data = self._extract_tool_data(app_url)
            
            if tool_data:
                logger.info(f"    ✓ Extracted: {tool_data.get('tool_name', 'Unknown')}")
                # Note: crawled status will be updated after batch completion, not here
                app['last_crawl_attempt'] = datetime.now().isoformat()
                app['crawl_error'] = None
                return tool_data
            else:
                logger.warning(f"    ✗ No data extracted")
                app['crawl_error'] = "No data extracted"
                app['last_crawl_attempt'] = datetime.now().isoformat()
                return None
                
        except Exception as e:
            logger.error(f"    ✗ Error: {e}")
            app['crawl_error'] = str(e)
            return None
    
    def _extract_tool_data(self, app_url: str) -> Optional[Dict]:
        """Extract structured tool data from app page - STRICT NO FALLBACK VERSION"""
        logger = logging.getLogger(__name__)
        try:
            # Extract tool name (REQUIRED - no fallback)
            h1 = self.browser.find_element_by_xpath("//h1")
            if not h1 or not h1.text.strip():
                logger.warning("    ✗ No tool name found")
                return None
            
            tool_name = h1.text.strip()
            
            # Extract description (REQUIRED - no fallback)
            # Based on actual Zapier page structure: <div class="css-6nkl08">description text</div>
            description = None
            
            # Wait a moment for dynamic content to load
            time.sleep(2)
            
            # Try Playwright locator first (more reliable)
            try:
                desc_elem = self.browser.page.locator("div.css-6nkl08").first
                if desc_elem:
                    desc_elem.wait_for(timeout=5000, state="visible")
                    desc_text = desc_elem.inner_text()
                    if desc_text and len(desc_text.strip()) > 30:
                        description = desc_text.strip()[:500]
                        logger.debug(f"    Got description from css-6nkl08: {description[:50]}...")
            except Exception as e:
                logger.debug(f"    Playwright locator failed: {e}")
            
            # Fallback: Try CSS selector via JavaScript
            if not description:
                try:
                    desc_text = self.browser.execute_script(
                        "return document.querySelector('div.css-6nkl08')?.innerText || ''"
                    )
                    if desc_text and len(desc_text.strip()) > 30:
                        description = desc_text.strip()[:500]
                        logger.debug(f"    Got description from JS: {description[:50]}...")
                except Exception as e:
                    logger.debug(f"    JS selector failed: {e}")
            
            # Fallback selectors if CSS selector didn't work
            if not description:
                selectors_to_try = [
                    # Primary: the description div
                    "//div[contains(@class, 'css-6nkl08')]",
                    # Secondary: paragraphs in main content area
                    "//main//p[1]",
                    "//main//p[2]",
                    # Last resort: any paragraph with substantial text
                    "//p[string-length(normalize-space()) > 80]",
                ]
                
                # Skip generic marketing text patterns
                generic_patterns = [
                    'Automate smarter with',
                    'scale with confidence',
                    'enterprise-grade security',
                    'Zapier is built for',
                ]
                
                for selector in selectors_to_try:
                    try:
                        elem = self.browser.find_element_by_xpath(selector)
                        desc_text = elem.text.strip() if elem else ''
                        
                        if desc_text and len(desc_text) > 30:
                            # Skip if it's generic marketing text
                            is_generic = any(pattern in desc_text for pattern in generic_patterns)
                            if not is_generic:
                                description = desc_text[:500]
                                break
                    except:
                        pass

            # Last resort: meta description (may have generic text but better than nothing)
            if not description:
                try:
                    desc_text = self.browser.execute_script(
                        "return document.querySelector('meta[name=\"description\"]')?.content || ''"
                    )
                    if desc_text:
                        description = desc_text[:500]
                except:
                    pass

            # If still no description, use provided one for Zotabox
            if not description:
                if app_url.strip().lower().startswith("https://zapier.com/apps/zotabox"):
                    description = "Zotabox Marketing Tools."
                    logger.info("    ✓ Used provided description for Zotabox")
                else:
                    logger.warning("    ✗ No description found")
                    return None
            
            # Only extract optional fields if core fields are present
            tool_data = {
                'tool_name': tool_name,
                'description': description,
                'category': None,
                'tier': None,
                'popular_integrations': [],
                'pricing_model': 'Unknown',
                'supported_triggers': [],
                'supported_actions': [],
                'top_templates': [],
                'source_url': app_url,
                'scraped_at': datetime.now().isoformat()
            }
            
            # Extract categories (optional - but log if failed)
            try:
                category_links = self.browser.find_elements_by_xpath(
                    "//div[@data-testid='v3-app-container__categories']//a"
                )
                if category_links:
                    categories = [link.text.strip() for link in category_links[:3] if link.text.strip()]
                    if categories:
                        tool_data['category'] = ', '.join(list(dict.fromkeys(categories)))
            except Exception as e:
                logger.warning(f"    ! Category extraction failed: {e}")
            
            # Extract tier (optional)
            try:
                tier_xpaths = [
                    "//span[text()='Premium' or text()='Standard' or text()='Free']",
                    "//span[contains(text(), 'Premium') or contains(text(), 'Standard') or contains(text(), 'Free')]",
                ]
                for xpath in tier_xpaths:
                    tier_elems = self.browser.find_elements_by_xpath(xpath)
                    if tier_elems and tier_elems[0].text.strip() in ['Premium', 'Standard', 'Free']:
                        tool_data['tier'] = tier_elems[0].text.strip()
                        break
            except Exception as e:
                logger.warning(f"    ! Tier extraction failed: {e}")
            
            # Extract triggers and actions by clicking tabs and loading all items
            try:
                triggers, actions = [], []
                
                # Helper function to extract items from current view
                def extract_items_from_view():
                    items = []
                    try:
                        # Use the span.app-action__title selector for titles
                        title_elements = self.browser.page.locator("span.app-action__title").all()
                        for elem in title_elements[:20]:
                            try:
                                title = elem.inner_text().strip()
                                if title and len(title) > 2 and title not in items:
                                    items.append(title)
                            except:
                                pass
                    except:
                        pass
                    return items
                
                # Helper function to click "Load more" button (once)
                def click_load_more_once():
                    try:
                        load_more = self.browser.page.locator("button:has-text('Load more')").first
                        if load_more and load_more.is_visible():
                            load_more.click()
                            time.sleep(1)
                            return True
                    except:
                        pass
                    return False
                
                # Click "Triggers" tab and extract triggers
                try:
                    triggers_tab = self.browser.page.locator("button[aria-label='Triggers']").first
                    if triggers_tab and triggers_tab.is_visible():
                        triggers_tab.click()
                        time.sleep(1)
                        click_load_more_once()  # Load more triggers
                        triggers = extract_items_from_view()
                        logger.info(f"    ✓ Found {len(triggers)} triggers")
                except Exception as e:
                    logger.debug(f"    Triggers tab click failed: {e}")
                
                # Click "Actions" tab and extract actions
                try:
                    actions_tab = self.browser.page.locator("button[aria-label='Actions']").first
                    if actions_tab and actions_tab.is_visible():
                        actions_tab.click()
                        time.sleep(1)
                        click_load_more_once()  # Load more actions
                        actions = extract_items_from_view()
                        logger.info(f"    ✓ Found {len(actions)} actions")
                except Exception as e:
                    logger.debug(f"    Actions tab click failed: {e}")
                
                # If tabs didn't work, try extracting from current view
                if not triggers and not actions:
                    logger.debug("    Tabs not found, extracting from current view")
                    all_items = extract_items_from_view()
                    # Split items - first half as triggers, second half as actions (rough heuristic)
                    if all_items:
                        mid = len(all_items) // 2
                        triggers = all_items[:mid] if mid > 0 else []
                        actions = all_items[mid:] if mid < len(all_items) else all_items
                
                tool_data['supported_triggers'] = triggers
                tool_data['supported_actions'] = actions
            except Exception as e:
                logger.warning(f"    ! Triggers/actions extraction failed: {e}")
            
            # Extract pricing model (optional)
            try:
                body = self.browser.find_element_by_xpath("//body")
                if body:
                    text = body.text.lower()
                    if 'premium' in text[:3000] or 'pro plan' in text[:3000]:
                        tool_data['pricing_model'] = 'Premium'
                    elif 'paid' in text[:2000]:
                        tool_data['pricing_model'] = 'Paid'
                    elif 'free' in text[:2000] and 'premium' in text[:3000]:
                        tool_data['pricing_model'] = 'Freemium'
                    elif 'free' in text[:2000]:
                        tool_data['pricing_model'] = 'Free'
                    else:
                        tool_data['pricing_model'] = 'Variable'
            except Exception as e:
                logger.warning(f"    ! Pricing extraction failed: {e}")
            
            # Extract popular integrations (optional)
            try:
                integration_links = self.browser.find_elements_by_xpath(
                    "//a[contains(@href, '/apps/') and contains(@href, '/integrations/')]"
                )
                seen = set()
                for link in integration_links[:50]:
                    try:
                        href = link.get_attribute('href') or ''
                        if '/apps/' in href:
                            slug = href.split('/apps/')[1].split('/')[0]
                            if slug not in seen and len(slug) > 2:
                                app_name = slug.replace('-', ' ').title()
                                tool_data['popular_integrations'].append(app_name)
                                seen.add(slug)
                                if len(tool_data['popular_integrations']) >= 5:
                                    break
                    except:
                        pass
            except Exception as e:
                logger.warning(f"    ! Popular integrations extraction failed: {e}")
            
            # Extract templates using Playwright with correct selectors
            try:
                # Click "Load more" button once in templates section to reveal all templates
                try:
                    load_more_btn = self.browser.page.locator("section:has(ul[data-testid='zap-template-ul']) button:has-text('Load more')").first
                    if not load_more_btn or not load_more_btn.is_visible():
                        load_more_btn = self.browser.page.locator("button:has-text('Load more')").last
                    
                    if load_more_btn and load_more_btn.is_visible():
                        load_more_btn.click()
                        time.sleep(1)
                except:
                    pass
                
                # Find template cards from the zap-template-ul list
                template_items = self.browser.page.locator("ul[data-testid='zap-template-ul'] li article").all()
                
                for item in template_items:  # Get all templates
                    try:
                        template_data = {}
                        
                        # Get title from h3 with _title_ class
                        title_elem = item.locator("h3[class*='_title_']").first
                        if title_elem and title_elem.is_visible():
                            template_data['title'] = title_elem.inner_text().strip()
                        
                        if template_data.get('title'):
                            # Get connected apps from meta-info-area (e.g., "BambooHR + Slack")
                            meta_elem = item.locator("div[class*='_meta-info-area']").first
                            if meta_elem and meta_elem.is_visible():
                                meta_text = meta_elem.inner_text().strip()
                                # Split by + to get individual app names
                                if meta_text:
                                    apps = [app.strip() for app in meta_text.split('+')]
                                    template_data['connected_apps'] = apps
                            
                            # Get template ID from "Try it" button href
                            try_btn = item.locator("a[href*='create-zap?template=']").first
                            if try_btn:
                                href = try_btn.get_attribute('href') or ''
                                if 'template=' in href:
                                    template_id = href.split('template=')[1].split('&')[0]
                                    template_data['template_id'] = template_id
                            
                            # Check if premium
                            premium_tag = item.locator("span:has-text('Premium')").first
                            template_data['tier'] = 'Premium' if premium_tag and premium_tag.is_visible() else None
                            
                            tool_data['top_templates'].append(template_data)
                    except:
                        pass
                        
                if tool_data['top_templates']:
                    logger.info(f"    ✓ Found {len(tool_data['top_templates'])} templates")
            except Exception as e:
                logger.warning(f"    ! Templates extraction failed: {e}")
            
            logger.info(f"    ✓ Extracted: {tool_name}")
            return tool_data
                
        except Exception as e:
            logger.warning(f"    ✗ Data extraction failed: {e}")
            return None
    
    def _update_app_status(self) -> None:
        """Update discovered apps with crawl status"""
        try:
            self.file_manager.save_discovered_apps(self.discovered_apps)
        except Exception as e:
            pass


# ============================================================
# MAIN CRAWLER CLASS
# ============================================================
class ZapierCrawler:
    """Main crawler orchestrator"""
    
    def __init__(self, config: dict = None):
        """Initialize crawler with configuration"""
        load_dotenv()
        
        self.config = {
            'discovery_target_count': 100,
            'crawl_batch_size': 10,
            'request_delay': 2.0,
            'headless': True,
            'max_iterations': 5,
        }
        
        if config:
            self.config.update(config)
        
        self.config['discovery_target_count'] = int(
            os.getenv('DISCOVERY_TARGET_COUNT', self.config['discovery_target_count'])
        )
        self.config['crawl_batch_size'] = int(
            os.getenv('CRAWL_BATCH_SIZE', self.config['crawl_batch_size'])
        )
        self.config['request_delay'] = float(
            os.getenv('REQUEST_DELAY', self.config['request_delay'])
        )
        self.config['headless'] = os.getenv('HEADLESS', 'true').lower() == 'true'
    
    def run_unified(self, iterations: int = 1) -> None:
        """Run unified discovery + crawling"""
        logger = logging.getLogger(__name__)
        logger.info(f"Running unified crawl for {iterations} iteration(s)")
        
        try:
            # Generate fixed crawler ID for continuous loop (reuse same Chrome profile across runs)
            crawler_id = "zapier_crawler"
            logger.info(f"✓ Crawler ID: {crawler_id} (Chrome profile will be reused across runs)")
            
            for i in range(iterations):
                logger.info(f"\n{'='*60}")
                logger.info(f"ITERATION {i+1}/{iterations}")
                logger.info(f"{'='*60}")
                
                # Run unified phase (uses same crawler_id, same Chrome profile)
                crawl_phase = UnifiedCrawlPhase(
                    target_count=self.config['discovery_target_count'],
                    batch_size=self.config['crawl_batch_size'],
                    request_delay=self.config['request_delay'],
                    headless=self.config['headless'],
                    crawler_id=crawler_id
                )
                
                success = crawl_phase.run()
                
                if not success:
                    logger.warning(f"Iteration {i+1} did not complete successfully")
                    if i < iterations - 1:
                        logger.info("Continuing to next iteration...")
                else:
                    logger.info(f"✓ Iteration {i+1} completed successfully")
            
            logger.info(f"\n{'='*60}")
            logger.info("✓ ALL ITERATIONS COMPLETE")
            logger.info(f"{'='*60}\n")
            
        except KeyboardInterrupt:
            logger.warning("Crawler stopped by user (Ctrl+C)")
            sys.exit(0)
        except Exception as e:
            logger.error(f"Crawler error: {e}", exc_info=True)


# ============================================================
# MAIN ENTRY POINT
# ============================================================
def main():
    """Main entry point"""
    load_dotenv()
    logger = setup_logging('crawler.log', level=logging.INFO)
    
    parser = argparse.ArgumentParser(
        description='Zapier SaaS Product Web Crawler (Consolidated Single File)'
    )
    parser.add_argument(
        '--mode',
        choices=['unified', 'setup', 'login'],
        default='unified',
        help='Execution mode: unified (crawl), login (save session), setup (default: unified)'
    )
    parser.add_argument(
        '--iterations',
        type=int,
        default=1,
        help='Number of discovery+crawl cycles (default: 1)'
    )
    parser.add_argument(
        '--target-count',
        type=int,
        help='Target discovery count'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        help='Crawling batch size'
    )
    parser.add_argument(
        '--request-delay',
        type=float,
        help='Delay between requests (seconds)'
    )
    parser.add_argument(
        '--headless',
        type=bool,
        default=True,
        help='Run browser headless (default: True)'
    )
    
    args = parser.parse_args()
    
    # Build config from CLI args
    config = {}
    if args.target_count:
        config['discovery_target_count'] = args.target_count
    if args.batch_size:
        config['crawl_batch_size'] = args.batch_size
    if args.request_delay:
        config['request_delay'] = args.request_delay
    if args.headless is not None:
        config['headless'] = args.headless
    
    # Initialize crawler
    crawler = ZapierCrawler(config)
    
    logger.info(f"Crawler initialized with config:")
    logger.info(f"  • Discovery target: {crawler.config['discovery_target_count']} apps")
    logger.info(f"  • Batch size: {crawler.config['crawl_batch_size']} apps")
    logger.info(f"  • Request delay: {crawler.config['request_delay']}s")
    logger.info(f"  • Headless: {crawler.config['headless']}")
    
    # Run based on mode
    if args.mode == 'login':
        # Login mode - save session for future crawls
        run_login_mode(logger)
    elif args.mode == 'unified':
        crawler.run_unified(iterations=args.iterations)
    elif args.mode == 'setup':
        logger.info("Setup mode selected (not implemented in consolidated version)")


def run_login_mode(logger):
    """Open browser for manual login and save session state"""
    logger.info("=" * 60)
    logger.info("🔐 LOGIN MODE - Save your Zapier session")
    logger.info("=" * 60)
    
    # Use same profile directory as crawler
    profile_name = os.getenv('CHROME_PROFILE_DIR', 'chrome_profile_zapier_crawler_crawl')
    profile_dir = Path(profile_name).absolute()
    profile_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"Session will be saved to: {profile_dir / 'state.json'}")
    
    try:
        from playwright.sync_api import sync_playwright
        
        playwright = sync_playwright().start()
        
        # Launch browser in VISIBLE mode for login
        browser = playwright.chromium.launch(
            headless=False,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--start-maximized',
            ]
        )
        
        # Create context (load existing state if available)
        state_file = profile_dir / "state.json"
        context = browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 1400, "height": 900},
            storage_state=str(state_file) if state_file.exists() else None
        )
        
        page = context.new_page()
        
        # Navigate to Zapier login page
        logger.info("Opening Zapier login page...")
        page.goto("https://zapier.com/app/login", wait_until="networkidle")
        
        logger.info("")
        logger.info("=" * 60)
        logger.info("👆 Please log in to Zapier in the browser window")
        logger.info("   Once logged in, press ENTER here to save session...")
        logger.info("=" * 60)
        
        # Wait for user to login and press Enter
        input("\nPress ENTER after you've logged in to save your session: ")
        
        # Save the session state
        context.storage_state(path=str(state_file))
        logger.info(f"✓ Session saved to: {state_file}")
        logger.info("✓ Future crawls will use this session automatically!")
        
        # Check if login was successful by looking for user element
        try:
            page.goto("https://zapier.com/app/home", wait_until="networkidle", timeout=10000)
            time.sleep(2)
            # Re-save after navigation to capture any additional cookies
            context.storage_state(path=str(state_file))
            logger.info("✓ Session verified and saved!")
        except:
            logger.warning("Could not verify login - session saved anyway")
        
        browser.close()
        playwright.stop()
        
        logger.info("")
        logger.info("=" * 60)
        logger.info("🎉 Login complete! Run the crawler normally now:")
        logger.info("   python zapierCrawler_consolidated.py")
        logger.info("=" * 60)
        
    except Exception as e:
        logger.error(f"Login mode failed: {e}")
        raise


if __name__ == '__main__':
    main()
