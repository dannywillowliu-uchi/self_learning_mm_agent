"""
Kalshi API client for data collection and order execution.
"""
import os
import time
import json
import base64
import requests
from typing import Dict, List, Optional
from datetime import datetime
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.backends import default_backend

from ..config import KALSHI_API_BASE, KALSHI_API_KEY_ID, KALSHI_PRIVATE_KEY


class KalshiClient:
    """
    Kalshi API client with RSA signature authentication.

    Supports both data collection (orderbooks, markets) and
    order execution (place, cancel).
    """

    def __init__(
        self,
        api_key_id: str = None,
        private_key_str: str = None,
        base_url: str = None
    ):
        self.base_url = base_url or KALSHI_API_BASE
        self.api_key_id = api_key_id or KALSHI_API_KEY_ID

        private_key_str = private_key_str or KALSHI_PRIVATE_KEY
        if private_key_str:
            self.private_key = serialization.load_pem_private_key(
                private_key_str.encode(),
                password=None,
                backend=default_backend()
            )
        else:
            self.private_key = None

        self.session = requests.Session()
        self.session.headers.update({
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        })
        self.timeout = 10

    def _sign_request(self, method: str, path: str) -> tuple:
        """Sign request with private key using PSS padding."""
        timestamp = str(int(time.time() * 1000))
        full_path = "/trade-api/v2" + path
        msg_string = timestamp + method + full_path

        signature = self.private_key.sign(
            msg_string.encode('utf-8'),
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH
            ),
            hashes.SHA256()
        )
        return timestamp, base64.b64encode(signature).decode('utf-8')

    def _make_request(
        self,
        method: str,
        path: str,
        params: Dict = None,
        json_data: Dict = None
    ) -> requests.Response:
        """Make authenticated request."""
        full_path_for_sig = path
        if params:
            query_string = '&'.join([f"{k}={v}" for k, v in sorted(params.items())])
            full_path_for_sig = f"{path}?{query_string}"

        timestamp, signature = self._sign_request(method, full_path_for_sig)

        headers = {
            'KALSHI-ACCESS-KEY': self.api_key_id,
            'KALSHI-ACCESS-SIGNATURE': signature,
            'KALSHI-ACCESS-TIMESTAMP': timestamp,
        }

        url = self.base_url + path

        if method == 'GET':
            return self.session.get(url, headers=headers, params=params, timeout=self.timeout)
        elif method == 'POST':
            body = json.dumps(json_data) if json_data else ""
            return self.session.post(url, headers=headers, data=body, timeout=self.timeout)
        elif method == 'DELETE':
            return self.session.delete(url, headers=headers, timeout=self.timeout)
        else:
            raise ValueError(f"Unsupported method: {method}")

    # ==================== Market Data ====================

    def get_markets(
        self,
        status: str = 'open',
        limit: int = 100,
        cursor: str = None,
        series_ticker: str = None,
        event_ticker: str = None,
        ticker: str = None
    ) -> Dict:
        """Get list of markets."""
        params = {'limit': str(limit)}
        if status:
            params['status'] = status
        if cursor:
            params['cursor'] = cursor
        if series_ticker:
            params['series_ticker'] = series_ticker
        if event_ticker:
            params['event_ticker'] = event_ticker
        if ticker:
            params['ticker'] = ticker

        response = self._make_request('GET', '/markets', params=params)
        response.raise_for_status()
        return response.json()

    def get_market(self, ticker: str) -> Dict:
        """Get single market details."""
        response = self._make_request('GET', f'/markets/{ticker}')
        response.raise_for_status()
        return response.json()

    def get_orderbook(self, ticker: str) -> Dict:
        """
        Get orderbook for a market.

        Returns:
            Dict with 'yes', 'no' lists of [price, size] and 'latency_ms'
        """
        start = time.time()
        response = self._make_request('GET', f'/markets/{ticker}/orderbook')
        latency_ms = (time.time() - start) * 1000
        response.raise_for_status()

        data = response.json()
        orderbook = data.get('orderbook', {})

        return {
            'yes': orderbook.get('yes', []),
            'no': orderbook.get('no', []),
            'latency_ms': latency_ms
        }

    def get_trades(
        self,
        ticker: str,
        limit: int = 100,
        cursor: str = None
    ) -> Dict:
        """Get recent trades for a market."""
        params = {'ticker': ticker, 'limit': str(limit)}
        if cursor:
            params['cursor'] = cursor

        response = self._make_request('GET', '/markets/trades', params=params)
        response.raise_for_status()
        return response.json()

    def search_markets(
        self,
        query: str = '',
        status: str = 'open',
        limit: int = 50
    ) -> List[Dict]:
        """Search for markets by ticker prefix."""
        params = {'limit': str(limit), 'status': status}
        if query:
            params['ticker'] = query.upper()

        response = self._make_request('GET', '/markets', params=params)
        response.raise_for_status()
        return response.json().get('markets', [])

    def get_events(self, status: str = 'open', limit: int = 100) -> Dict:
        """Get events (groups of related markets)."""
        params = {'status': status, 'limit': str(limit)}
        response = self._make_request('GET', '/events', params=params)
        response.raise_for_status()
        return response.json()

    # ==================== Account ====================

    def get_balance(self) -> Dict:
        """Get account balance."""
        response = self._make_request('GET', '/portfolio/balance')
        response.raise_for_status()
        return response.json()

    def get_positions(self) -> List[Dict]:
        """Get current open positions."""
        response = self._make_request('GET', '/portfolio/positions')
        response.raise_for_status()
        data = response.json()
        return data.get('market_positions', data.get('positions', []))

    # ==================== Orders ====================

    def place_order(
        self,
        ticker: str,
        side: str,      # 'yes' or 'no'
        action: str,    # 'buy' or 'sell'
        count: int,     # contracts
        price: int,     # cents (1-99)
        order_type: str = 'limit',
        client_order_id: str = None
    ) -> Dict:
        """
        Place an order.

        Args:
            ticker: Market ticker
            side: 'yes' or 'no'
            action: 'buy' or 'sell'
            count: Number of contracts
            price: Price in cents (1-99)
            order_type: 'limit' or 'market'
            client_order_id: Optional client-provided order ID

        Returns:
            Order response from Kalshi
        """
        start_time = time.time()

        order_data = {
            'ticker': ticker,
            'client_order_id': client_order_id or f'order_{int(time.time() * 1000)}',
            'side': side,
            'action': action,
            'count': count,
            'type': order_type,
        }

        # Set price based on side
        if side == 'yes':
            order_data['yes_price'] = price
        else:
            order_data['no_price'] = price

        response = self._make_request('POST', '/portfolio/orders', json_data=order_data)
        response.raise_for_status()

        result = response.json()
        result['execution_latency_ms'] = (time.time() - start_time) * 1000
        return result

    def cancel_order(self, order_id: str) -> Dict:
        """Cancel an order by ID."""
        response = self._make_request('DELETE', f'/portfolio/orders/{order_id}')
        response.raise_for_status()
        return response.json()

    def get_order(self, order_id: str) -> Dict:
        """Get order status."""
        response = self._make_request('GET', f'/portfolio/orders/{order_id}')
        response.raise_for_status()
        return response.json()

    def get_orders(
        self,
        ticker: str = None,
        status: str = None
    ) -> Dict:
        """Get orders, optionally filtered."""
        params = {}
        if ticker:
            params['ticker'] = ticker
        if status:
            params['status'] = status

        response = self._make_request('GET', '/portfolio/orders', params=params)
        response.raise_for_status()
        return response.json()

    def get_fills(
        self,
        ticker: str = None,
        order_id: str = None,
        min_ts: int = None,
        max_ts: int = None,
        limit: int = 100,
        cursor: str = None
    ) -> Dict:
        """
        Get fills (executed trades) for the account.

        A fill is when an order is matched and traded.

        Args:
            ticker: Filter by market ticker
            order_id: Filter by specific order ID
            min_ts: Minimum timestamp (epoch seconds)
            max_ts: Maximum timestamp (epoch seconds)
            limit: Number of fills to return (default 100)
            cursor: Pagination cursor

        Returns:
            Dict with 'fills' list containing:
            - trade_id: Unique trade identifier
            - ticker: Market ticker
            - side: 'yes' or 'no'
            - action: 'buy' or 'sell'
            - count: Number of contracts
            - yes_price: Price in cents (if yes side)
            - no_price: Price in cents (if no side)
            - is_taker: Whether we were the taker
            - created_time: When the fill occurred
            - order_id: The order that was filled
        """
        params = {'limit': str(limit)}
        if ticker:
            params['ticker'] = ticker
        if order_id:
            params['order_id'] = order_id
        if min_ts:
            params['min_ts'] = str(min_ts)
        if max_ts:
            params['max_ts'] = str(max_ts)
        if cursor:
            params['cursor'] = cursor

        response = self._make_request('GET', '/portfolio/fills', params=params)
        response.raise_for_status()
        return response.json()

    def get_market_trades(
        self,
        ticker: str,
        limit: int = 100,
        cursor: str = None,
        min_ts: int = None,
        max_ts: int = None
    ) -> Dict:
        """
        Get public trade history for a market.

        This returns ALL trades on the market, not just your own.
        Useful for understanding market activity and fill probabilities.

        Args:
            ticker: Market ticker
            limit: Number of trades to return
            cursor: Pagination cursor
            min_ts: Minimum timestamp
            max_ts: Maximum timestamp

        Returns:
            Dict with 'trades' list containing:
            - trade_id: Unique trade ID
            - ticker: Market ticker
            - count: Number of contracts
            - yes_price: Price in cents
            - taker_side: 'yes' or 'no' (who crossed the spread)
            - created_time: Trade timestamp
        """
        params = {'ticker': ticker, 'limit': str(limit)}
        if cursor:
            params['cursor'] = cursor
        if min_ts:
            params['min_ts'] = str(min_ts)
        if max_ts:
            params['max_ts'] = str(max_ts)

        response = self._make_request('GET', '/markets/trades', params=params)
        response.raise_for_status()
        return response.json()

    # ==================== Utilities ====================

    def is_authenticated(self) -> bool:
        """Check if we can authenticate."""
        try:
            self.get_balance()
            return True
        except Exception:
            return False


class KalshiDataClient:
    """
    Read-only Kalshi client for fetching market data without authentication.

    Kalshi's market data endpoints are public and don't require auth.
    Use this for paper trading or data collection without credentials.
    """

    def __init__(self, base_url: str = None):
        self.base_url = base_url or KALSHI_API_BASE
        self.session = requests.Session()
        self.session.headers.update({
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        })
        self.timeout = 10

    def _get(self, path: str, params: Dict = None) -> Dict:
        """Make unauthenticated GET request."""
        url = self.base_url + path
        response = self.session.get(url, params=params, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def get_market(self, ticker: str) -> Dict:
        """Get single market details including current prices."""
        return self._get(f'/markets/{ticker}').get('market', {})

    def get_markets(
        self,
        status: str = 'open',
        limit: int = 100,
        cursor: str = None,
        series_ticker: str = None,
        event_ticker: str = None,
    ) -> Dict:
        """Get list of markets with current prices."""
        params = {'limit': str(limit)}
        if status:
            params['status'] = status
        if cursor:
            params['cursor'] = cursor
        if series_ticker:
            params['series_ticker'] = series_ticker
        if event_ticker:
            params['event_ticker'] = event_ticker
        return self._get('/markets', params=params)

    def get_orderbook(self, ticker: str) -> Dict:
        """Get orderbook for a market."""
        start = time.time()
        data = self._get(f'/markets/{ticker}/orderbook')
        latency_ms = (time.time() - start) * 1000

        orderbook = data.get('orderbook', {})
        return {
            'yes': orderbook.get('yes', []),
            'no': orderbook.get('no', []),
            'latency_ms': latency_ms
        }

    def search_markets(
        self,
        query: str = '',
        status: str = 'open',
        limit: int = 50,
        series_ticker: str = None,
    ) -> List[Dict]:
        """Search for markets."""
        params = {'limit': str(limit), 'status': status}
        if query:
            params['ticker'] = query.upper()
        if series_ticker:
            params['series_ticker'] = series_ticker

        return self._get('/markets', params=params).get('markets', [])

    def get_events(self, status: str = 'open', limit: int = 100) -> Dict:
        """Get events."""
        params = {'status': status, 'limit': str(limit)}
        return self._get('/events', params=params)


if __name__ == '__main__':
    # Quick test
    client = KalshiClient()

    print("Testing API connection...")
    if client.is_authenticated():
        print("✓ Authenticated")
        balance = client.get_balance()
        print(f"Balance: ${balance.get('balance', 0) / 100:.2f}")
    else:
        print("✗ Not authenticated - check credentials")

    # Get some markets
    markets = client.search_markets('', limit=5)
    print(f"\nFound {len(markets)} markets:")
    for m in markets[:5]:
        print(f"  {m['ticker']}: {m['title'][:60]}")
