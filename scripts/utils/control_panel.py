#!/usr/bin/env python3
"""
Control Panel Class
Google Sheet mirror for script runs. All Google Sheets I/O goes through this class.

The web UI is the front-end now; the Sheet only receives copies of results:
- the Log tab gets one row per finished run (log_execution)
- other tabs, for example "System Health", are fetched with _get_or_create_sheet
"""

import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime
import os
from enum import Enum
import logging


class ScriptStatus(Enum):
    """Result values written to the Log tab."""
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class ControlPanel:
    """
    Control panel class for mirroring script results to Google Sheets.
    
    This class handles:
    - Authentication with Google Sheets API
    - Logging execution details to a Log sheet
    
    Attributes:
        workbook: The gspread workbook object
        log_sheet: The Log worksheet for execution tracking
        logger: Python logger for local logging
    """
    
    def __init__(self, spreadsheet_name: str, credentials_path: str = "credentials.json",
                 log_sheet_name: str = "Log"):
        """
        Initialize the Control Panel and authenticate with Google Sheets.
        
        Args:
            spreadsheet_name: Name of the Google Spreadsheet
            credentials_path: Path to the service account credentials JSON file
            log_sheet_name: Name of the Log worksheet
            
        Raises:
            FileNotFoundError: If credentials file is not found
            gspread.exceptions.SpreadsheetNotFound: If spreadsheet doesn't exist
        """
        self.spreadsheet_name = spreadsheet_name
        self.credentials_path = credentials_path
        self.log_sheet_name = log_sheet_name
        
        # Setup logging
        self.logger = self._setup_logger()
        
        # Authenticate and initialize sheets
        self.client = self._authenticate()
        self.workbook = self._open_workbook()
        self.log_sheet = self._get_or_create_sheet(log_sheet_name, self._init_log_sheet)
        
        self.logger.info(f"✅ Control Panel initialized for spreadsheet: {spreadsheet_name}")
    
    def _setup_logger(self) -> logging.Logger:
        """Setup local Python logger."""
        logger = logging.getLogger(__name__)
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                '[%(asctime)s] %(levelname)s: %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
        return logger
    
    def _authenticate(self) -> gspread.Client:
        """
        Authenticate with Google Sheets API using service account credentials.
        
        Returns:
            Authenticated gspread client
            
        Raises:
            FileNotFoundError: If credentials file not found
        """
        if not os.path.exists(self.credentials_path):
            raise FileNotFoundError(
                f"Credentials file not found: {self.credentials_path}\n"
                "Please ensure credentials.json is in the project root."
            )
        
        scope = [
            "https://spreadsheets.google.com/feeds",
            "https://www.googleapis.com/auth/drive"
        ]
        
        creds = ServiceAccountCredentials.from_json_keyfile_name(
            self.credentials_path, scope
        )
        client = gspread.authorize(creds)
        self.logger.info("🔗 Successfully authenticated with Google Sheets API")
        return client
    
    def _open_workbook(self) -> gspread.Spreadsheet:
        """
        Open the Google Spreadsheet.
        
        Returns:
            Spreadsheet object
            
        Raises:
            gspread.exceptions.SpreadsheetNotFound: If spreadsheet doesn't exist
        """
        try:
            workbook = self.client.open(self.spreadsheet_name)
            self.logger.info(f"📊 Opened spreadsheet: {self.spreadsheet_name}")
            return workbook
        except gspread.exceptions.SpreadsheetNotFound:
            raise gspread.exceptions.SpreadsheetNotFound(
                f"Could not find spreadsheet: {self.spreadsheet_name}\n"
                f"Make sure it exists and the service account has access."
            )
    
    def _get_or_create_sheet(self, sheet_name: str, init_func) -> gspread.Worksheet:
        """
        Get a worksheet or create it if it doesn't exist.
        
        Args:
            sheet_name: Name of the worksheet
            init_func: Function to call to initialize headers if creating new sheet
            
        Returns:
            Worksheet object
        """
        try:
            worksheet = self.workbook.worksheet(sheet_name)
            self.logger.info(f"📋 Accessed existing worksheet: {sheet_name}")
        except gspread.exceptions.WorksheetNotFound:
            self.logger.info(f"📋 Creating new worksheet: {sheet_name}")
            worksheet = self.workbook.add_worksheet(title=sheet_name, rows=1000, cols=10)
            init_func(worksheet)
        
        return worksheet
    
    def _init_log_sheet(self, worksheet: gspread.Worksheet) -> None:
        """Initialize Log sheet with headers."""
        headers = ["Timestamp", "Script Name", "Status", "Message", "Details"]
        worksheet.append_row(headers)
        self.logger.info("   Log sheet initialized with headers")
    
    def log_execution(self, script_name: str, status: ScriptStatus, 
                     message: str = "", details: str = "") -> bool:
        """
        Log an execution event to the Log sheet. Can be used independently or called 
        throughout script execution for detailed tracking.
        
        Args:
            script_name: Name of the script
            status: Execution status
            message: Human-readable message about execution
            details: Additional technical details
            
        Returns:
            True if successful, False otherwise
        """
        return self._log_status_change(script_name, status, message, details)
    
    def _log_status_change(self, script_name: str, status: ScriptStatus, 
                          message: str = "", details: str = "") -> bool:
        """
        Internal method to log status changes to the Log sheet.
        
        Args:
            script_name: Name of the script
            status: ScriptStatus
            message: Status message
            details: Additional details
            
        Returns:
            True if successful, False otherwise
        """
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.log_sheet.append_row([
                timestamp,
                script_name,
                status.value,
                message,
                details
            ])
            return True
        except Exception as e:
            self.logger.error(f"❌ Error logging to Log sheet: {e}")
            return False
