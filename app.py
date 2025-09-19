from flask import Flask, jsonify, request
from flask_cors import CORS
import pandas as pd
import os
import numpy as np
import requests
from scipy.stats import binom
from pydantic import BaseModel, validator
from typing import List, Optional
from datetime import datetime

# Create Flask app
app = Flask(__name__)

# Enable CORS for all routes
CORS(app)

# Pydantic model for stock data
class StockData(BaseModel):
    Date: str
    Open: Optional[float]
    High: Optional[float]
    Low: Optional[float]
    Close: Optional[float]
    Volume: Optional[float]
    EMA_12: Optional[float]
    EMA_26: Optional[float]
    MACD_Line: Optional[float]
    Signal_Line: Optional[float]
    Histogram: Optional[float]
    Binomial_Probability: Optional[float]

    @validator('*', pre=True, allow_reuse=True)
    def replace_nan_with_none(cls, v):
        if pd.isna(v):
            return None
        return v

def calculate_binomial_probability(n, k, p):
    if n < 0 or k < 0 or k > n or p < 0 or p > 1:
        raise ValueError("Invalid parameters for binomial calculation")
    return binom.pmf(k, n, p)

def fetch_data_from_api(symbol, interval, start_date, end_date):
    """
    Fetch data from the new OHLC API endpoint
    """
    url = "https://ohlca-date-api-331576355022.us-central1.run.app/"
    params = {
        'symbol': symbol,
        'interval': interval,
        'start_date': start_date,
        'end_date': end_date
    }
    
    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        
        data = response.json()
        
        # The API returns a dictionary with a "data" key containing the list of OHLC objects
        if isinstance(data, dict) and 'data' in data and isinstance(data['data'], list):
            # Convert the list of dictionaries to DataFrame
            df = pd.DataFrame(data['data'])
            
            # Rename columns to match our expected format (lowercase to proper case)
            column_mapping = {
                'open': 'Open',
                'high': 'High',
                'low': 'Low',
                'close': 'Close',
                'volume': 'Volume',
                'date': 'Date'
            }
            df = df.rename(columns=column_mapping)
            
            # Convert date string to datetime and set as index
            df['Date'] = pd.to_datetime(df['Date'])
            df = df.set_index('Date')
            
            # Convert numeric columns to float
            numeric_columns = ['Open', 'High', 'Low', 'Close', 'Volume']
            for col in numeric_columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            
            # Sort by date to ensure chronological order
            df = df.sort_index()
            
            return df
            
        else:
            raise ValueError("Unexpected API response format. Expected dictionary with 'data' key containing list.")
            
    except requests.exceptions.RequestException as e:
        raise Exception(f"API request failed: {str(e)}")
    except ValueError as e:
        raise Exception(f"API response parsing failed: {str(e)}")
    except Exception as e:
        raise Exception(f"Unexpected error: {str(e)}")

def process_data(data, n, k, p):
    """
    Process the data by calculating technical indicators and binomial probability
    """
    try:
        # Make sure we're working with a DataFrame
        if not isinstance(data, pd.DataFrame):
            raise ValueError("Expected DataFrame for processing")
        
        # Calculate MACD only if we have enough data points
        if len(data) < 26:
            raise ValueError("Insufficient data points for MACD calculation (need at least 26)")
        
        # Calculate MACD
        data['EMA_12'] = data['Close'].ewm(span=12, adjust=False).mean()
        data['EMA_26'] = data['Close'].ewm(span=26, adjust=False).mean()
        data['MACD_Line'] = data['EMA_12'] - data['EMA_26']
        data['Signal_Line'] = data['MACD_Line'].ewm(span=9, adjust=False).mean()
        data['Histogram'] = data['MACD_Line'] - data['Signal_Line']

        # Calculate Binomial Probability
        binomial_prob = calculate_binomial_probability(n, k, p)
        data['Binomial_Probability'] = binomial_prob

        # Reset index to move Date to a column
        data = data.reset_index()

        # Clean column names
        data.columns = [str(col) for col in data.columns]
        data['Date'] = data['Date'].astype(str)

        # Replace NaN values with None for JSON serialization
        data = data.replace({np.nan: None})

        return data
        
    except Exception as e:
        raise Exception(f"Data processing failed: {str(e)}")

@app.route('/')
def home():
    return "Welcome to the Stock Data API. Access data at /data?symbol=<SYMBOL>&interval=<INTERVAL>&start=<YYYY-MM-DD>&end=<YYYY-MM-DD>&n=<N>&k=<K>&p=<P>"

@app.route('/data')
def serve_data():
    # Get query parameters
    symbol = request.args.get('symbol', default='AAPL', type=str)
    interval = request.args.get('interval', default='1d', type=str)
    start_date = request.args.get('start', default='2024-01-01', type=str)
    end_date = request.args.get('end', default='2024-01-31', type=str)
    n = request.args.get('n', default=10, type=int)
    k = request.args.get('k', default=5, type=int)
    p = request.args.get('p', default=0.5, type=float)

    # Validate parameters
    if not symbol or not interval:
        return jsonify({'error': 'Symbol and interval are required parameters'}), 400

    try:
        datetime.strptime(start_date, '%Y-%m-%d')
        datetime.strptime(end_date, '%Y-%m-%d')
    except ValueError:
        return jsonify({'error': 'Invalid date format. Use YYYY-MM-DD'}), 400

    try:
        # Fetch data from API
        print(f"Fetching data for {symbol} from {start_date} to {end_date}")
        raw_data = fetch_data_from_api(symbol, interval, start_date, end_date)
        
        # Check if data is empty
        if raw_data.empty:
            return jsonify({'error': 'No data found for the given parameters'}), 404
        
        print(f"Successfully fetched {len(raw_data)} data points")
        
        # Process data
        processed_data = process_data(raw_data, n, k, p)
        
        # Validate and return data
        validated_data = [StockData(**row).dict() for row in processed_data.to_dict(orient='records')]
        return jsonify(validated_data)
        
    except Exception as e:
        print(f"Error: {str(e)}")
        return jsonify({'error': str(e)}), 400

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, debug=True)