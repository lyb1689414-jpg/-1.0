import ccxt
import hmac
import hashlib
import time
import logging
import urllib.parse
import requests

logger = logging.getLogger(__name__)

FAPI_TESTNET = "https://testnet.binancefuture.com"
FAPI_PROD = "https://fapi.binance.com"


class BinanceClient:
    def __init__(self, api_key: str = "", api_secret: str = "", use_testnet: bool = True):
        self.api_key = api_key
        self.api_secret = api_secret
        self.use_testnet = use_testnet
        self._exchange = None

    @property
    def _base_url(self):
        return FAPI_TESTNET if self.use_testnet else FAPI_PROD

    # ========== ccxt（通用行情/账户） ==========

    def _get_exchange(self):
        if self._exchange is None:
            config = {
                "apiKey": self.api_key,
                "secret": self.api_secret,
                "enableRateLimit": True,
                "options": {"defaultType": "future"},
            }
            ex = getattr(ccxt, "binanceusdm")(config)
            if self.use_testnet:
                ex.set_sandbox_mode(True)
            self._exchange = ex
        return self._exchange

    def test_connection(self):
        try:
            ex = self._get_exchange()
            ex.fetch_balance()
            return True, "连接成功"
        except Exception as e:
            return False, str(e)

    def fetch_balance(self):
        ex = self._get_exchange()
        balance = ex.fetch_balance()
        usdt = balance.get("USDT", {})
        return {"total": usdt.get("total", 0), "free": usdt.get("free", 0), "used": usdt.get("used", 0)}

    def fetch_positions(self):
        ex = self._get_exchange()
        positions = ex.fetch_positions()
        result = []
        for p in positions:
            if float(p.get("contracts", 0)) != 0:
                result.append({
                    "symbol": p["symbol"], "side": p["side"],
                    "contracts": p["contracts"], "entry_price": p["entryPrice"],
                    "mark_price": p["markPrice"], "unrealized_pnl": p["unrealizedPnl"],
                    "leverage": p.get("leverage", 1),
                })
        return result

    def fetch_ticker(self, symbol: str):
        ex = self._get_exchange()
        t = ex.fetch_ticker(symbol)
        return {"price": t["last"], "high_24h": t["high"], "low_24h": t["low"],
                "volume_24h": t["baseVolume"], "change_pct": t["percentage"]}

    def fetch_ohlcv(self, symbol: str, timeframe: str = "1h", limit: int = 100):
        ex = self._get_exchange()
        ohlcv = ex.fetch_ohlcv(symbol, timeframe, limit=limit)
        return [{"time": o[0], "open": o[1], "high": o[2], "low": o[3], "close": o[4], "volume": o[5]} for o in ohlcv]

    def fetch_recent_trades_price(self, symbol: str, limit: int = 50):
        ex = self._get_exchange()
        trades = ex.fetch_trades(symbol, limit=limit)
        return [t["price"] for t in trades] if trades else []

    # ========== HMAC 签名 ==========

    def _sign_request(self, method: str, path: str, params: dict = None):
        if params is None:
            params = {}
        params["timestamp"] = int(time.time() * 1000)

        query = urllib.parse.urlencode(params, doseq=True)
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        url = f"{self._base_url}{path}?{query}&signature={signature}"
        headers = {"X-MBX-APIKEY": self.api_key}

        if method == "GET":
            resp = requests.get(url, headers=headers, timeout=15)
        elif method == "POST":
            resp = requests.post(url, headers=headers, timeout=15)
        elif method == "DELETE":
            resp = requests.delete(url, headers=headers, timeout=15)
        else:
            raise ValueError(f"Unknown method: {method}")

        data = resp.json()
        if "code" in data and data["code"] < 0:
            raise Exception(f"币安API错误 [{data['code']}]: {data.get('msg', '')}")
        return data

    # ========== 合约网格 API ==========

    def create_grid(self, symbol: str, quantity: float, leverage: int,
                    lower_price: float, upper_price: float, grid_num: int,
                    grid_type: str = "ARITHMETIC",
                    stop_loss_price: float = None,
                    take_profit_price: float = None):
        """
        创建合约网格。币安接收后全权执行交易，无需程序干预。
        """
        params = {
            "symbol": symbol,
            "quantity": str(quantity),
            "leverage": leverage,
            "gridType": grid_type,
            "lowerPrice": str(lower_price),
            "upperPrice": str(upper_price),
            "gridNum": grid_num,
            "profitShare": "0",
        }
        if stop_loss_price:
            params["stopLossPrice"] = str(stop_loss_price)
        if take_profit_price:
            params["takeProfitPrice"] = str(take_profit_price)

        logger.info(f"创建网格: {symbol} {lower_price}-{upper_price} {grid_num}格 {leverage}x")
        return self._sign_request("POST", "/fapi/v1/grid/order/order", params)

    def close_grid(self, grid_order_id: int):
        """关闭/停止网格"""
        logger.info(f"关闭网格: {grid_order_id}")
        return self._sign_request("POST", "/fapi/v1/grid/order/close",
                                  {"gridOrderId": grid_order_id})

    def get_grid_detail(self, grid_order_id: int):
        """查询单个网格详情"""
        return self._sign_request("GET", "/fapi/v1/grid/order/detail",
                                  {"gridOrderId": grid_order_id})

    def get_grid_list(self, symbol: str = None, page: int = 1, limit: int = 100):
        """查询网格列表"""
        params = {"page": page, "limit": limit}
        if symbol:
            params["symbol"] = symbol
        return self._sign_request("GET", "/fapi/v1/grid/order/list", params)

    def get_grid_profit(self, grid_order_id: int):
        """查询网格利润"""
        return self._sign_request("GET", "/fapi/v1/grid/order/profit",
                                  {"gridOrderId": grid_order_id})

    def modify_grid(self, grid_order_id: int, stop_loss_price: float = None,
                    take_profit_price: float = None):
        """修改网格止损止盈"""
        params = {"gridOrderId": grid_order_id}
        if stop_loss_price is not None:
            params["stopLossPrice"] = str(stop_loss_price)
        if take_profit_price is not None:
            params["takeProfitPrice"] = str(take_profit_price)
        return self._sign_request("POST", "/fapi/v1/grid/order/modify", params)
