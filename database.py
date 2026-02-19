import sqlite3
import json
from datetime import datetime, timedelta
from contextlib import contextmanager
import os
from dotenv import load_dotenv

# load environment variables (DATABASE_URL for remote Postgres)
load_dotenv()
DATABASE_URL = os.getenv('DATABASE_URL')
USE_POSTGRES = bool(DATABASE_URL)

DATABASE_NAME = 'casher.db'

@contextmanager
def get_db():
    """Context manager for database connections.
    If DATABASE_URL is provided we open a PostgreSQL connection via psycopg2;
    otherwise we fall back to the local sqlite file.  The object yielded
    supports the same cursor/execute API used throughout the code.
    """
    if USE_POSTGRES:
        import psycopg2
        from psycopg2.extras import DictCursor

        conn = psycopg2.connect(DATABASE_URL)
        # wrapper to translate sqlite-style "?" parameters to "%s" for psycopg2
        class PgConnectionWrapper:
            def __init__(self, real_conn):
                self._conn = real_conn
            def cursor(self):
                real = self._conn.cursor(cursor_factory=DictCursor)
                return PgCursorWrapper(real)
            def commit(self):
                return self._conn.commit()
            def rollback(self):
                return self._conn.rollback()
            def execute(self, sql, params=None):
                with self.cursor() as cur:
                    return cur.execute(sql, params)
            def executemany(self, sql, param_list):
                with self.cursor() as cur:
                    return cur.executemany(sql, param_list)
            def close(self):
                return self._conn.close()
        class PgCursorWrapper:
            def __init__(self, real):
                self._cur = real
            def execute(self, sql, params=None):
                if params is not None:
                    sql = sql.replace('?', '%s')
                return self._cur.execute(sql, params)
            def executemany(self, sql, param_list):
                if param_list:
                    sql = sql.replace('?', '%s')
                return self._cur.executemany(sql, param_list)
            def __enter__(self):
                return self
            def __exit__(self, exc_type, exc_val, exc_tb):
                self._cur.close()
            def __getattr__(self, name):
                return getattr(self._cur, name)
        wrapped = PgConnectionWrapper(conn)
        try:
            yield wrapped
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DATABASE_NAME, timeout=30)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()

def _init_db_postgres(conn):
    """Create/upgrade schema on a PostgreSQL database."""
    # users table
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            phone TEXT,
            password_hash TEXT NOT NULL,
            recovery_code TEXT,
            recovery_expiry TIMESTAMP,
            remember_token TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT")
    conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_code TEXT")
    conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_expiry TIMESTAMP")

    # settings table
    conn.execute('''
        CREATE TABLE IF NOT EXISTS settings (
            id SERIAL PRIMARY KEY,
            user_id INTEGER,
            store_name TEXT DEFAULT 'اسم المحل',
            currency TEXT DEFAULT 'IQD',
            theme TEXT DEFAULT 'light',
            is_initialized INTEGER DEFAULT 0,
            smtp_server TEXT DEFAULT 'smtp.gmail.com',
            smtp_port INTEGER DEFAULT 587,
            smtp_user TEXT,
            smtp_password TEXT,
            smtp_sender TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')
    for col, col_def in [
        ('user_id','INTEGER'),
        ('is_initialized','INTEGER DEFAULT 0'),
        ('smtp_server',"TEXT DEFAULT 'smtp.gmail.com'"),
        ('smtp_port','INTEGER DEFAULT 587'),
        ('smtp_user','TEXT'),
        ('smtp_password','TEXT'),
        ('smtp_sender','TEXT')
    ]:
        conn.execute(f'ALTER TABLE settings ADD COLUMN IF NOT EXISTS {col} {col_def}')

    # customers
    conn.execute('''
        CREATE TABLE IF NOT EXISTS customers (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            phone TEXT,
            address TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')
    conn.execute("ALTER TABLE customers ADD COLUMN IF NOT EXISTS user_id INTEGER")

    # debts
    conn.execute('''
        CREATE TABLE IF NOT EXISTS debts (
            id SERIAL PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            date TEXT NOT NULL,
            time TEXT NOT NULL,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
        )
    ''')

    # payments
    conn.execute('''
        CREATE TABLE IF NOT EXISTS payments (
            id SERIAL PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            date TEXT NOT NULL,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
        )
    ''')

    # indexes
    conn.execute('CREATE INDEX IF NOT EXISTS idx_debts_customer ON debts(customer_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_payments_customer ON payments(customer_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_debts_date ON debts(date)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(date)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_customers_user ON customers(user_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_settings_user ON settings(user_id)')


def init_db():
    """Initialize database with schema"""
    with get_db() as conn:
        if USE_POSTGRES:
            _init_db_postgres(conn)
            return
        cursor = conn.cursor()
        
        # Users table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                phone TEXT,
                password_hash TEXT NOT NULL,
                recovery_code TEXT,
                recovery_expiry TIMESTAMP,
                remember_token TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Migration: Add phone, recovery_code, recovery_expiry if they don't exist
        cursor.execute("PRAGMA table_info(users)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'phone' not in columns:
            cursor.execute('ALTER TABLE users ADD COLUMN phone TEXT')
        if 'recovery_code' not in columns:
            cursor.execute('ALTER TABLE users ADD COLUMN recovery_code TEXT')
        if 'recovery_expiry' not in columns:
            cursor.execute('ALTER TABLE users ADD COLUMN recovery_expiry TIMESTAMP')

        # Settings table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                store_name TEXT DEFAULT 'اسم المحل',
                currency TEXT DEFAULT 'IQD',
                theme TEXT DEFAULT 'light',
                is_initialized INTEGER DEFAULT 0,
                smtp_server TEXT DEFAULT 'smtp.gmail.com',
                smtp_port INTEGER DEFAULT 587,
                smtp_user TEXT,
                smtp_password TEXT,
                smtp_sender TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        ''')
        
        # Migration: Add columns if they don't exist
        cursor.execute("PRAGMA table_info(settings)")
        columns = [column[1] for column in cursor.fetchall()]
        
        if 'user_id' not in columns:
            cursor.execute('ALTER TABLE settings ADD COLUMN user_id INTEGER')
            # Assign existing settings to user ID 4 (mohammd.07721368350@gmail.com) or 1 as fallback
            cursor.execute('UPDATE settings SET user_id = 4 WHERE user_id IS NULL')

        if 'is_initialized' not in columns:
            cursor.execute('ALTER TABLE settings ADD COLUMN is_initialized INTEGER DEFAULT 0')
            
        smtp_columns = {
            'smtp_server': "TEXT DEFAULT 'smtp.gmail.com'",
            'smtp_port': "INTEGER DEFAULT 587",
            'smtp_user': "TEXT",
            'smtp_password': "TEXT",
            'smtp_sender': "TEXT"
        }
        
        for col, col_def in smtp_columns.items():
            if col not in columns:
                cursor.execute(f'ALTER TABLE settings ADD COLUMN {col} {col_def}')
        
        # Customers table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                phone TEXT,
                address TEXT,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        ''')
        
        # Migration: Add user_id to customers
        cursor.execute("PRAGMA table_info(customers)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'user_id' not in columns:
            cursor.execute('ALTER TABLE customers ADD COLUMN user_id INTEGER')
            # Assign existing customers to user ID 4
            cursor.execute('UPDATE customers SET user_id = 4 WHERE user_id IS NULL')

        # Debts table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS debts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
            )
        ''')
        
        # Payments table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                date TEXT NOT NULL,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
            )
        ''')
        
        # Create indexes for better performance
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_debts_customer ON debts(customer_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_payments_customer ON payments(customer_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_debts_date ON debts(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_customers_user ON customers(user_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_settings_user ON settings(user_id)')

# Customer CRUD operations
def add_customer(user_id, name, phone='', address='', notes=''):
    """Add a new customer"""
    with get_db() as conn:
        cursor = conn.cursor()
        query = '''
            INSERT INTO customers (user_id, name, phone, address, notes) 
            VALUES (?, ?, ?, ?, ?)
        '''
        if USE_POSTGRES:
            query += ' RETURNING id'
        cursor.execute(query, (user_id, name, phone, address, notes))
        if USE_POSTGRES:
            return cursor.fetchone()[0]
        return cursor.lastrowid

def get_all_customers(user_id):
    """Get all customers for a user with their balances"""
    with get_db() as conn:
        if not USE_POSTGRES:
            conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute('''
            SELECT 
                id,
                name,
                phone,
                address,
                notes,
                (SELECT COALESCE(SUM(amount), 0) FROM debts WHERE customer_id = customers.id) as total_debt,
                (SELECT COALESCE(SUM(amount), 0) FROM payments WHERE customer_id = customers.id) as total_paid
            FROM customers 
            WHERE user_id = ?
            ORDER BY name
        ''', (user_id,))
        
        rows = cursor.fetchall()
        results = []
        for row in rows:
            customer = dict(row)
            customer['balance'] = customer['total_debt'] - customer['total_paid']
            results.append(customer)
            
        return results

def get_customer(user_id, customer_id):
    """Get a specific customer with details"""
    with get_db() as conn:
        if not USE_POSTGRES:
            conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get customer details and totals
        cursor.execute('''
            SELECT 
                id, name, phone, address, notes,
                (SELECT COALESCE(SUM(amount), 0) FROM debts WHERE customer_id = customers.id) as total_debt,
                (SELECT COALESCE(SUM(amount), 0) FROM payments WHERE customer_id = customers.id) as total_paid
            FROM customers 
            WHERE id = ? AND user_id = ?
        ''', (customer_id, user_id))
        
        row = cursor.fetchone()
        if not row:
            return None
        
        customer = dict(row)
        customer['balance'] = customer['total_debt'] - customer['total_paid']
        
        # Get debts
        cursor.execute('''
            SELECT * FROM debts WHERE customer_id = ? ORDER BY date DESC, time DESC
        ''', (customer_id,))
        customer['debts'] = [dict(r) for r in cursor.fetchall()]
        
        # Get payments
        cursor.execute('''
            SELECT * FROM payments WHERE customer_id = ? ORDER BY date DESC
        ''', (customer_id,))
        customer['payments'] = [dict(r) for r in cursor.fetchall()]
        
        return customer

def update_customer(user_id, customer_id, name, phone='', address='', notes=''):
    """Update customer information"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE customers 
            SET name = ?, phone = ?, address = ?, notes = ?, 
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ?
        ''', (name, phone, address, notes, customer_id, user_id))
        return cursor.rowcount > 0

def delete_customer(user_id, customer_id):
    """Delete a customer"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('DELETE FROM customers WHERE id = ? AND user_id = ?', (customer_id, user_id))
        return cursor.rowcount > 0

# Debt operations
def add_debt(user_id, customer_id, amount, date, time, description=''):
    """Add a new debt"""
    # Verify customer belongs to user
    customer = get_customer(user_id, customer_id)
    if not customer:
        return None
        
    with get_db() as conn:
        cursor = conn.cursor()
        query = '''
            INSERT INTO debts (customer_id, amount, date, time, description) 
            VALUES (?, ?, ?, ?, ?)
        '''
        if USE_POSTGRES:
            query += ' RETURNING id'
        cursor.execute(query, (customer_id, amount, date, time, description))
        if USE_POSTGRES:
            return cursor.fetchone()[0]
        return cursor.lastrowid

def get_customer_debts(user_id, customer_id):
    """Get all debts for a customer"""
    # Verify customer belongs to user
    customer = get_customer(user_id, customer_id)
    if not customer:
        return []

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, customer_id, amount, date, time, description, created_at
            FROM debts
            WHERE customer_id = ?
            ORDER BY date DESC, time DESC
        ''', (customer_id,))
        return [dict(row) for row in cursor.fetchall()]

def get_all_debts(user_id):
    """Get all debts for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT d.*, c.name as customer_name
            FROM debts d
            JOIN customers c ON d.customer_id = c.id
            WHERE c.user_id = ?
            ORDER BY d.date DESC, d.time DESC
        ''', (user_id,))
        return [dict(row) for row in cursor.fetchall()]

# Payment operations
def add_payment(user_id, customer_id, amount, date, notes=''):
    """Add a new payment"""
    # Verify customer belongs to user
    customer = get_customer(user_id, customer_id)
    if not customer:
        return None
        
    with get_db() as conn:
        cursor = conn.cursor()
        query = '''
            INSERT INTO payments (customer_id, amount, date, notes) 
            VALUES (?, ?, ?, ?)
        '''
        if USE_POSTGRES:
            query += ' RETURNING id'
        cursor.execute(query, (customer_id, amount, date, notes))
        if USE_POSTGRES:
            return cursor.fetchone()[0]
        return cursor.lastrowid

def get_customer_payments(user_id, customer_id):
    """Get all payments for a customer"""
    # Verify customer belongs to user
    customer = get_customer(user_id, customer_id)
    if not customer:
        return []

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, customer_id, amount, date, notes, created_at
            FROM payments
            WHERE customer_id = ?
            ORDER BY date DESC
        ''', (customer_id,))
        return [dict(row) for row in cursor.fetchall()]

def get_all_payments(user_id):
    """Get all payments for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT p.*, c.name as customer_name
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            WHERE c.user_id = ?
            ORDER BY p.date DESC
        ''', (user_id,))
        return [dict(row) for row in cursor.fetchall()]

# Dashboard statistics
def get_dashboard_stats(user_id):
    """Get dashboard statistics for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Total current debts (Sum of all individual customer balances)
        cursor.execute('''
            SELECT 
                (SELECT COALESCE(SUM(amount), 0) FROM debts d JOIN customers c2 ON d.customer_id = c2.id WHERE c2.user_id = ?) -
                (SELECT COALESCE(SUM(amount), 0) FROM payments p JOIN customers c3 ON p.customer_id = c3.id WHERE c3.user_id = ?)
        ''', (user_id, user_id))
        result = cursor.fetchone()
        total_debts = result[0] if result and result[0] else 0
        
        # Number of indebted customers (customers with balance > 0)
        cursor.execute('''
            SELECT COUNT(*) FROM (
                SELECT c.id
                FROM customers c
                WHERE c.user_id = ?
                AND (
                    (SELECT COALESCE(SUM(amount), 0) FROM debts WHERE customer_id = c.id) -
                    (SELECT COALESCE(SUM(amount), 0) FROM payments WHERE customer_id = c.id)
                ) > 0
            )
        ''', (user_id,))
        indebted_count = cursor.fetchone()[0] or 0
        
        # Today's payments
        today = datetime.now().strftime('%Y-%m-%d')
        cursor.execute('''
            SELECT COALESCE(SUM(p.amount), 0) as today_payments
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            WHERE c.user_id = ? AND p.date = ?
        ''', (user_id, today))
        result = cursor.fetchone()
        today_payments = result[0] if result and result[0] else 0
        
        return {
            'total_debts': total_debts,
            'indebted_customers': indebted_count,
            'today_payments': today_payments
        }

def get_recent_operations(user_id, limit=10):
    """Get recent debts and payments combined for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT 
                'debt' as type,
                d.id,
                d.customer_id,
                c.name as customer_name,
                d.amount,
                d.date,
                d.time as time,
                d.description as notes,
                d.created_at
            FROM debts d
            JOIN customers c ON d.customer_id = c.id
            WHERE c.user_id = ?
            
            UNION ALL
            
            SELECT 
                'payment' as type,
                p.id,
                p.customer_id,
                c.name as customer_name,
                p.amount,
                p.date,
                '' as time,
                p.notes,
                p.created_at
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            WHERE c.user_id = ?
            
            ORDER BY created_at DESC
            LIMIT ?
        ''', (user_id, user_id, limit))
        return [dict(row) for row in cursor.fetchall()]

# Settings operations
def get_settings(user_id):
    """Get application settings for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM settings WHERE user_id = ?', (user_id,))
        row = cursor.fetchone()
        
        if not row:
            # Create default settings for this user if not exist
            cursor.execute('''
                INSERT INTO settings (user_id, store_name, currency, theme, is_initialized) 
                VALUES (?, 'اسم المحل', 'IQD', 'light', 0)
            ''', (user_id,))
            cursor.execute('SELECT * FROM settings WHERE user_id = ?', (user_id,))
            row = cursor.fetchone()
            
        return dict(row)

def update_settings(user_id, store_name=None, currency=None, theme=None, is_initialized=None, 
                    smtp_server=None, smtp_port=None, smtp_user=None, smtp_password=None, smtp_sender=None):
    """Update application settings for a user"""
    with get_db() as conn:
        cursor = conn.cursor()
        # Ensure settings exist
        get_settings(user_id)
        
        updates = []
        params = []
        
        fields = {
            'store_name': store_name,
            'currency': currency,
            'theme': theme,
            'is_initialized': is_initialized,
            'smtp_server': smtp_server,
            'smtp_port': smtp_port,
            'smtp_user': smtp_user,
            'smtp_password': smtp_password,
            'smtp_sender': smtp_sender
        }
        
        for field, value in fields.items():
            if value is not None:
                updates.append(f'{field} = ?')
                params.append(value)
        
        if updates:
            updates.append('updated_at = CURRENT_TIMESTAMP')
            params.append(user_id)
            query = f"UPDATE settings SET {', '.join(updates)} WHERE user_id = ?"
            cursor.execute(query, params)
            return cursor.rowcount > 0
        return False

# User operations
def add_user(email, password_hash, phone=''):
    """Add a new user"""
    with get_db() as conn:
        cursor = conn.cursor()
        try:
            query = '''
                INSERT INTO users (email, phone, password_hash) 
                VALUES (?, ?, ?)
            '''
            if USE_POSTGRES:
                query += ' RETURNING id'
            cursor.execute(query, (email, phone, password_hash))
            if USE_POSTGRES:
                user_id = cursor.fetchone()[0]
            else:
                user_id = cursor.lastrowid
            
            # Create default settings for new user
            cursor.execute('''
                INSERT INTO settings (user_id, store_name, currency, theme, is_initialized) 
                VALUES (?, 'اسم المحل', 'IQD', 'light', 0)
            ''', (user_id,))
            
            return user_id
        except Exception as e:
            # sqlite3.IntegrityError or psycopg2.UniqueViolation will bubble as Exception
            return None

def get_user_by_email(email):
    """Get user by email"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE email = ?', (email,))
        row = cursor.fetchone()
        return dict(row) if row else None
        
def get_user_by_id(user_id):
    """Get user by ID"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

def update_remember_token(email, token):
    """Update remember me token"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE users SET remember_token = ? WHERE email = ?
        ''', (token, email))
        return cursor.rowcount > 0

def get_user_by_token(token):
    """Get user by remember token"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM users WHERE remember_token = ?', (token,))
        row = cursor.fetchone()
        return dict(row) if row else None

def set_user_recovery_code(email, code, expiry_minutes=15):
    """Set recovery code for a user"""
    expiry = datetime.now() + timedelta(minutes=expiry_minutes)
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE users SET recovery_code = ?, recovery_expiry = ? WHERE email = ?
        ''', (code, expiry, email))
        return cursor.rowcount > 0

def reset_user_password(email, code, new_password_hash):
    """Reset password if code is valid"""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE users SET password_hash = ?, recovery_code = NULL, recovery_expiry = NULL 
            WHERE email = ? AND recovery_code = ? AND recovery_expiry > CURRENT_TIMESTAMP
        ''', (new_password_hash, email, code))
        return cursor.rowcount > 0

if __name__ == '__main__':
    init_db()
    print("Database initialized successfully!")
