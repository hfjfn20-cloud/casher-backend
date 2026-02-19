from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from datetime import datetime
import database as db
import auth
import os
from flask_mail import Mail, Message
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

# Email Configuration
app.config['MAIL_SERVER'] = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
app.config['MAIL_PORT'] = int(os.environ.get('MAIL_PORT', 587))
app.config['MAIL_USE_TLS'] = os.environ.get('MAIL_USE_TLS', 'True').lower() == 'true'
app.config['MAIL_USERNAME'] = os.environ.get('SMTP_USER')
app.config['MAIL_PASSWORD'] = os.environ.get('SMTP_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('SMTP_SENDER', app.config['MAIL_USERNAME'])

mail = Mail(app)

if not app.config['MAIL_USERNAME']:
    print("⚠️ WARNING: SMTP_USER not set. Email recovery will not work until you configure the .env file.")

# Initialize database on startup
db.init_db()

# Authentication endpoints
@app.route('/api/auth/register', methods=['POST'])
def register():
    data = request.json
    email = data.get('email')
    password = data.get('password')
    
    if not email or not password:
        return jsonify({'error': 'Email and password required'}), 400
    
    token, error = auth.register(email, password)
    if error:
        return jsonify({'error': error}), 400
        
    return jsonify({'token': token, 'email': email}), 201

@app.route('/api/auth/login', methods=['POST'])
def login():
    data = request.json
    email = data.get('email')
    password = data.get('password')
    remember = data.get('remember', False)
    
    if not email or not password:
        return jsonify({'error': 'Email and password required'}), 400
    
    token, error = auth.login(email, password, remember)
    if error:
        return jsonify({'error': error}), 401
    
    return jsonify({'token': token, 'email': email}), 200

@app.route('/api/auth/verify', methods=['POST'])
def verify_token():
    data = request.json
    token = data.get('token')
    
    if not token:
        return jsonify({'valid': False}), 400
    
    valid = auth.verify_token_validity(token)
    return jsonify({'valid': valid}), 200

@app.route('/api/auth/forgot-password', methods=['POST'])
def forgot_password():
    data = request.json
    email = data.get('email')
    
    if not email:
        return jsonify({'error': 'Email required'}), 400
    
    # Needs to determine user's SMTP settings. Since user is not logged in, 
    # we first find the user, then get their settings?
    # Actually, settings are per-user. If I am recovering password, whose SMTP do I use?
    # The system admin's SMTP? Or the user's own SMTP?
    # The requirement was "dynamic SMTP settings allowing users to configure their email provider details".
    # But usually password recovery is a system function.
    # If the user configured SMTP, it's for THEM to send emails to their customers?
    # Or for the system to send emails to them?
    # The prompt says: "I want each email to have its own database... duplicate this logic".
    # And "Settings: Configure SMTP".
    # If I forgot my password, I can't log in to check settings. 
    # So the system must use a global SMTP or the user's stored SMTP if possible without login.
    # Let's use the user's stored SMTP if available, or fallback to env vars.
    
    success, result = auth.forgot_password(email, mail)
    if not success:
        return jsonify({'error': result}), 404
        
    return jsonify({'message': 'Recovery code sent successfully', 'email': result}), 200

@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    data = request.json
    email = data.get('email')
    code = data.get('code')
    new_password = data.get('new_password')
    
    if not email or not code or not new_password:
        return jsonify({'error': 'Missing fields'}), 400
        
    success, error = auth.reset_password(email, code, new_password)
    if not success:
        return jsonify({'error': error}), 400
        
    return jsonify({'message': 'Password reset successfully'}), 200

# Dashboard
@app.route('/api/dashboard/stats', methods=['GET'])
@auth.require_auth
def dashboard_stats():
    stats = db.get_dashboard_stats(request.user_id)
    return jsonify(stats)

@app.route('/api/dashboard/recent', methods=['GET'])
@auth.require_auth
def recent_operations():
    limit = request.args.get('limit', 10, type=int)
    recent = db.get_recent_operations(request.user_id, limit)
    return jsonify(recent)

# Customers
@app.route('/api/customers', methods=['GET'])
@auth.require_auth
def get_customers():
    customers = db.get_all_customers(request.user_id)
    return jsonify(customers)

@app.route('/api/customers/<int:customer_id>', methods=['GET'])
@auth.require_auth
def get_customer(customer_id):
    customer = db.get_customer(request.user_id, customer_id)
    if customer:
        return jsonify(customer)
    return jsonify({'error': 'Customer not found'}), 404

@app.route('/api/customers', methods=['POST'])
@auth.require_auth
def add_customer():
    data = request.json
    name = data.get('name')
    phone = data.get('phone', '')
    address = data.get('address', '')
    notes = data.get('notes', '')
    
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    
    customer_id = db.add_customer(
        request.user_id,
        name, 
        phone, 
        address, 
        notes
    )
    return jsonify({'id': customer_id, 'message': 'Customer added successfully'}), 201

@app.route('/api/customers/<int:customer_id>', methods=['PUT'])
@auth.require_auth
def update_customer(customer_id):
    data = request.json
    name = data.get('name')
    phone = data.get('phone', '')
    address = data.get('address', '')
    notes = data.get('notes', '')
    
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    
    success = db.update_customer(
        request.user_id,
        customer_id,
        name,
        phone,
        address,
        notes
    )
    if success:
        return jsonify({'message': 'Customer updated successfully'})
    return jsonify({'error': 'Customer not found'}), 404

@app.route('/api/customers/<int:customer_id>', methods=['DELETE'])
@auth.require_auth
def delete_customer(customer_id):
    success = db.delete_customer(request.user_id, customer_id)
    if success:
        return jsonify({'message': 'Customer deleted successfully'})
    return jsonify({'error': 'Customer not found'}), 404

@app.route('/api/customers/<int:customer_id>/debts', methods=['GET'])
@auth.require_auth
def get_customer_debts(customer_id):
    debts = db.get_customer_debts(request.user_id, customer_id)
    return jsonify(debts)

@app.route('/api/customers/<int:customer_id>/payments', methods=['GET'])
@auth.require_auth
def get_customer_payments(customer_id):
    payments = db.get_customer_payments(request.user_id, customer_id)
    return jsonify(payments)

# Debt endpoints
@app.route('/api/debts', methods=['GET'])
@auth.require_auth
def get_debts():
    debts = db.get_all_debts(request.user_id)
    return jsonify(debts), 200

@app.route('/api/debts', methods=['POST'])
@auth.require_auth
def add_debt():
    data = request.json
    customer_id = data.get('customer_id')
    amount = data.get('amount')
    date = data.get('date', datetime.now().strftime('%Y-%m-%d'))
    time = data.get('time', datetime.now().strftime('%H:%M:%S'))
    description = data.get('description', '')
    
    if not customer_id or not amount:
        return jsonify({'error': 'Customer ID and amount are required'}), 400
    
    try:
        amount = float(amount)
        if amount <= 0:
            return jsonify({'error': 'Amount must be positive'}), 400
    except ValueError:
        return jsonify({'error': 'Invalid amount'}), 400
    
    debt_id = db.add_debt(
        request.user_id,
        customer_id,
        amount,
        date,
        time,
        description
    )
    if debt_id:
        return jsonify({'id': debt_id, 'message': 'Debt added successfully'}), 201
    return jsonify({'error': 'Failed to add debt (customer may not exist)'}), 400

# Payment endpoints
@app.route('/api/payments', methods=['GET'])
@auth.require_auth
def get_payments():
    payments = db.get_all_payments(request.user_id)
    return jsonify(payments), 200

@app.route('/api/payments', methods=['POST'])
@auth.require_auth
def create_payment():
    data = request.json
    customer_id = data.get('customer_id')
    amount = data.get('amount')
    date = data.get('date', datetime.now().strftime('%Y-%m-%d'))
    notes = data.get('notes', '')
    
    if not customer_id or not amount:
        return jsonify({'error': 'Customer ID and amount are required'}), 400
    
    try:
        amount = float(amount)
        if amount <= 0:
            return jsonify({'error': 'Amount must be positive'}), 400
    except ValueError:
        return jsonify({'error': 'Invalid amount'}), 400
    
    payment_id = db.add_payment(request.user_id, customer_id, amount, date, notes)
    return jsonify({'id': payment_id, 'message': 'Payment recorded successfully'}), 201

# Settings endpoints
@app.route('/api/settings', methods=['GET'])
@auth.require_auth
def get_settings():
    settings = db.get_settings(request.user_id)
    return jsonify(settings), 200

@app.route('/api/settings', methods=['PUT'])
@auth.require_auth
def update_settings():
    data = request.json
    store_name = data.get('store_name')
    currency = data.get('currency')
    theme = data.get('theme')
    is_initialized = data.get('is_initialized')
    
    # SMTP Settings
    smtp_server = data.get('smtp_server')
    smtp_port = data.get('smtp_port')
    smtp_user = data.get('smtp_user')
    smtp_password = data.get('smtp_password')
    smtp_sender = data.get('smtp_sender')
    
    success = db.update_settings(
        request.user_id,
        store_name, currency, theme, is_initialized,
        smtp_server, smtp_port, smtp_user, smtp_password, smtp_sender
    )
    
    if not success:
        return jsonify({'error': 'Failed to update settings'}), 400
    
    return jsonify({'message': 'Settings updated successfully'}), 200

# Reports endpoints
@app.route('/api/reports/daily', methods=['GET'])
@auth.require_auth
def daily_report():
    date = request.args.get('date', datetime.now().strftime('%Y-%m-%d'))
    
    with db.get_db() as conn:
        cursor = conn.cursor()
        
        # Debts for the day
        cursor.execute('''
            SELECT d.*, c.name as customer_name
            FROM debts d
            JOIN customers c ON d.customer_id = c.id
            WHERE d.date = ? AND c.user_id = ?
        ''', (date, request.user_id))
        debts = [dict(row) for row in cursor.fetchall()]
        
        # Payments for the day
        cursor.execute('''
            SELECT p.*, c.name as customer_name
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            WHERE p.date = ? AND c.user_id = ?
        ''', (date, request.user_id))
        payments = [dict(row) for row in cursor.fetchall()]
    
    total_debts = sum(d['amount'] for d in debts)
    total_payments = sum(p['amount'] for p in payments)
    
    return jsonify({
        'date': date,
        'debts': debts,
        'payments': payments,
        'total_debts': total_debts,
        'total_payments': total_payments
    }), 200

@app.route('/api/reports/monthly', methods=['GET'])
@auth.require_auth
def monthly_report():
    year = request.args.get('year', datetime.now().year, type=int)
    month = request.args.get('month', datetime.now().month, type=int)
    
    # Date range for the month
    start_date = f"{year}-{month:02d}-01"
    if month == 12:
        end_date = f"{year+1}-01-01"
    else:
        end_date = f"{year}-{month+1:02d}-01"
    
    with db.get_db() as conn:
        cursor = conn.cursor()
        
        # Debts for the month
        cursor.execute('''
            SELECT d.*, c.name as customer_name
            FROM debts d
            JOIN customers c ON d.customer_id = c.id
            WHERE d.date >= ? AND d.date < ? AND c.user_id = ?
        ''', (start_date, end_date, request.user_id))
        debts = [dict(row) for row in cursor.fetchall()]
        
        # Payments for the month
        cursor.execute('''
            SELECT p.*, c.name as customer_name
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            WHERE p.date >= ? AND p.date < ? AND c.user_id = ?
        ''', (start_date, end_date, request.user_id))
        payments = [dict(row) for row in cursor.fetchall()]
    
    total_debts = sum(d['amount'] for d in debts)
    total_payments = sum(p['amount'] for p in payments)
    
    return jsonify({
        'year': year,
        'month': month,
        'debts': debts,
        'payments': payments,
        'total_debts': total_debts,
        'total_payments': total_payments
    }), 200

@app.route('/api/reports/overdue', methods=['GET'])
@auth.require_auth
def overdue_report():
    # Use existing function which already filters by user_id
    customers = db.get_all_customers(request.user_id)
    overdue = [c for c in customers if c['balance'] > 0]
    overdue.sort(key=lambda x: x['balance'], reverse=True)
    
    return jsonify({
        'overdue_customers': overdue,
        'total_overdue': sum(c['balance'] for c in overdue)
    }), 200

if __name__ == '__main__':
    print("Starting Casher Backend Server...")
    print("Server running at: http://localhost:5000")
    print("Database initialized")
    app.run(debug=True, host='0.0.0.0', port=5000)
