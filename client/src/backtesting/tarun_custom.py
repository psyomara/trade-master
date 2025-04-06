import logging
from decimal import Decimal
from typing import Dict, List
import time

from hummingbot.core.data_type.common import OrderType, PriceType, TradeType
from hummingbot.core.data_type.order_candidate import OrderCandidate
from hummingbot.core.event.events import OrderFilledEvent
from hummingbot.strategy.script_strategy_base import ScriptStrategyBase
from hummingbot.data_feed.candles_feed.candles_factory import (
    CandlesFactory,
    CandlesConfig,
)
from hummingbot.connector.connector_base import ConnectorBase
import pandas_ta as ta


class NebulaMaker(ScriptStrategyBase):
    base_spread = Decimal("0.0001")
    buy_spread = Decimal("0.0001")
    sell_spread = Decimal("0.0001")
    order_refresh_time = 60
    order_refresh_time_base = 60
    order_amount = Decimal("0.4")
    create_timestamp = 0
    trading_pair = "ETH-USDT"
    exchange = "binance_paper_trade"
    price_source = PriceType.MidPrice
    candle_exchange = "binance"
    candles_interval = "1m"
    candles_length = 30
    max_records = 1000
    markets = {exchange: {trading_pair}}
    can_we_trade = True
    stop_loss_price = Decimal("0")
    cnt_orders = 0
    didwe_buy = False
    last_price_immediate = Decimal("0")
    last_price_not_immediate = Decimal("0")
    pnl = Decimal("0")
    buy_orders_count = 0
    sell_orders_count = 0
    last_pnl = Decimal("0")
    # New variables for hedging logic
    pending_hedge_order = False
    hedge_order_time = 0
    hedge_timeout = 10  # seconds to wait before using market order fallback
    hedge_order_type = None
    hedge_order_price = Decimal("0")
    hedge_order_amount = Decimal("0")
    # PnL tracking variables
    last_buy_price = Decimal("0")
    last_sell_price = Decimal("0")
    position_size = Decimal("0")
    realized_pnl = Decimal("0")
    unrealized_pnl = Decimal("0")
    # Add variables for tracking partial fills
    current_order_id = None
    current_order_fills = []
    current_order_type = None
    # Add stop loss cooldown tracking
    stop_loss_triggered = False
    stop_loss_cooldown_time = 0
    stop_loss_cooldown_period = 60  # 60 seconds cooldown

    def _init_(self, connectors: Dict[str, ConnectorBase]):
        super()._init_(connectors)
        self.candles = CandlesFactory.get_candle(
            CandlesConfig(
                connector=self.candle_exchange,
                trading_pair=self.trading_pair,
                interval=self.candles_interval,
                max_records=self.max_records,
            )
        )
        self.candles.start()
        # Reset PnL tracking
        self.pnl = Decimal("0")
        self.last_pnl = Decimal("0")
        self.realized_pnl = Decimal("0")
        self.unrealized_pnl = Decimal("0")
        self.position_size = Decimal("0")
        self.last_buy_price = Decimal("0")
        self.last_sell_price = Decimal("0")
        self.buy_orders_count = 0
        self.sell_orders_count = 0
        # Add variables for tracking partial fills
        self.current_order_id = None
        self.current_order_fills = []
        self.current_order_type = None
        # Add stop loss cooldown tracking
        self.stop_loss_triggered = False
        self.stop_loss_cooldown_time = 0
        self.stop_loss_cooldown_period = 60  # 60 seconds cooldown

    def on_stop(self):
        self.candles.stop()

    def on_tick(self):
        """Called on every tick (1 second interval)."""
        if not self.ready_to_trade:
            return

        # Check if we need to exit due to stop loss
        if self.check_stop_loss():
            self.logger().info("Stop loss triggered, placing exit order")
            current_price = self.connectors[self.exchange].get_price_by_type(self.trading_pair, self.price_source)

            # Cancel all existing orders first
            self.cancel_all_orders()

            # For LONG positions: sell to exit
            if self.position_size > 0:
                # Use market order for immediate execution
                sell_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=False,  # Use taker order for immediate execution
                    order_type=OrderType.MARKET,  # Use market order
                    order_side=TradeType.SELL,
                    amount=abs(self.position_size),
                    price=current_price,  # Price will be ignored for market orders
                )
                self.place_order(connector_name=self.exchange, order=sell_order)
                self.logger().info(f"Placed market sell order to exit LONG position")

            # For SHORT positions: buy to exit
            elif self.position_size < 0:
                # Use market order for immediate execution
                buy_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=False,  # Use taker order for immediate execution
                    order_type=OrderType.MARKET,  # Use market order
                    order_side=TradeType.BUY,
                    amount=abs(self.position_size),
                    price=current_price,  # Price will be ignored for market orders
                )
                self.place_order(connector_name=self.exchange, order=buy_order)
                self.logger().info(f"Placed market buy order to exit SHORT position")

            return

        # Check if we need to refresh orders
        if self.create_timestamp <= self.current_timestamp:
            self.logger().info("=== Starting new tick cycle ===")

            # Only cancel orders and create new proposals if we can trade
            if self.can_we_trade:
                self.logger().info("Can trade is True, canceling existing orders and creating new proposals")
                self.cancel_all_orders()
                proposals = self.create_proposal()
                self.place_orders(proposals)
            else:
                self.logger().info("Can trade is False, maintaining existing orders")

            self.create_timestamp = self.order_refresh_time + self.current_timestamp
            self.logger().info("=== Tick cycle completed ===")

    def check_hedge_timeout(self):
        """Check if we need to place a market order for hedging after timeout."""
        if self.pending_hedge_order:
            current_time = time.time()
            if current_time - self.hedge_order_time > self.hedge_timeout:
                self.logger().info(f"Hedging timeout reached. Placing limit order to hedge position.")

                # Place limit order to hedge
                if self.hedge_order_type == TradeType.BUY:
                    self.logger().info(f"Placing limit buy order to hedge position.")
                    # Use a slightly higher price to ensure fill
                    hedge_price = self.hedge_order_price * (Decimal("1") + Decimal("0.001"))
                    buy_order = OrderCandidate(
                        trading_pair=self.trading_pair,
                        is_maker=True,
                        order_type=OrderType.LIMIT,
                        order_side=TradeType.BUY,
                        amount=self.hedge_order_amount,
                        price=hedge_price,
                    )
                    self.place_order(connector_name=self.exchange, order=buy_order)
                elif self.hedge_order_type == TradeType.SELL:
                    self.logger().info(f"Placing limit sell order to hedge position.")
                    # Use a slightly lower price to ensure fill
                    hedge_price = self.hedge_order_price * (Decimal("1") - Decimal("0.001"))
                    sell_order = OrderCandidate(
                        trading_pair=self.trading_pair,
                        is_maker=True,
                        order_type=OrderType.LIMIT,
                        order_side=TradeType.SELL,
                        amount=self.hedge_order_amount,
                        price=hedge_price,
                    )
                    self.place_order(connector_name=self.exchange, order=sell_order)

                # Reset hedging flags
                self.pending_hedge_order = False
                self.hedge_order_time = 0
                self.hedge_order_type = None
                self.hedge_order_price = Decimal("0")
                self.hedge_order_amount = Decimal("0")

    def place_orders(self, proposal: List[OrderCandidate]) -> None:
        for order in proposal:
            self.place_order(connector_name=self.exchange, order=order)

    def place_order(self, connector_name: str, order: OrderCandidate):
        if order.order_side == TradeType.SELL:
            self.sell(
                connector_name=connector_name,
                trading_pair=order.trading_pair,
                amount=order.amount,
                order_type=order.order_type,
                price=order.price,
            )
        elif order.order_side == TradeType.BUY:
            self.buy(
                connector_name=connector_name,
                trading_pair=order.trading_pair,
                amount=order.amount,
                order_type=order.order_type,
                price=order.price,
            )

    def cancel_all_orders(self):
        for order in self.get_active_orders(connector_name=self.exchange):
            self.cancel(self.exchange, order.trading_pair, order.client_order_id)

    def get_candles_with_features(self):
        if self.candles.candles_df is None or self.candles.candles_df.empty:
            self.logger().warning("No candle data available yet.")
            return None

        candles_df = self.candles.candles_df.copy()
        candles_df["RSI"] = ta.rsi(candles_df["close"], length=self.candles_length)
        candles_df["EMA_50"] = ta.ema(candles_df["close"], length=10)
        candles_df["Volatility"] = (
            ta.natr(
                high=candles_df["high"], low=candles_df["low"], close=candles_df["close"], length=self.candles_length
            )
            / 100
        )
        buyers = candles_df["volume"][candles_df["close"] > candles_df["open"]].sum()
        sellers = candles_df["volume"][candles_df["close"] <= candles_df["open"]].sum()
        max_vol = max(buyers, sellers)
        if max_vol > 0:
            candles_df["Depth"] = (buyers - sellers) / max_vol
        else:
            candles_df["Depth"] = 0
        return candles_df

    def did_fill_order(self, event: OrderFilledEvent):
        """
        This method is triggered whenever an order is filled.

        :param event: OrderFilledEvent containing details about the filled order.
        """
        self.logger().info(f"Order Filled: {event}")

        # Check if this is a new order or part of an existing order
        if self.current_order_id != event.order_id:
            # New order started, process any accumulated fills from previous order
            if self.current_order_fills:
                self._process_complete_order(self.current_order_type, self.current_order_fills)

            # Reset for new order
            self.current_order_id = event.order_id
            self.current_order_type = event.trade_type
            self.current_order_fills = []

        # Add this fill to current order
        self.current_order_fills.append(event)

        # If this is a completed event (usually the last fill), process it
        if "CompletedEvent" in str(event._class_):
            self._process_complete_order(self.current_order_type, self.current_order_fills)
            self.current_order_id = None
            self.current_order_fills = []
            self.current_order_type = None

    def _process_complete_order(self, trade_type: TradeType, fills: List[OrderFilledEvent]):
        """
        Process a complete order after all fills are received.

        :param trade_type: The type of trade (BUY/SELL)
        :param fills: List of fill events for this order
        """
        # Calculate weighted average price and total amount
        total_amount = Decimal("0")
        weighted_price = Decimal("0")

        for fill in fills:
            total_amount += fill.amount
            weighted_price += fill.price * fill.amount

        if total_amount > Decimal("0"):
            weighted_price = weighted_price / total_amount

        if trade_type == TradeType.BUY:
            # For buy orders, track the buy price and update position
            self.last_buy_price = weighted_price
            self.position_size += total_amount
            self.buy_orders_count += 1
            self.didwe_buy = True  # Update position tracking

            # Calculate realized PnL if we're closing a short position
            if self.last_sell_price > Decimal("0"):
                # Calculate realized PnL from the previous sell
                realized_pnl = (self.last_sell_price - weighted_price) * total_amount
                self.realized_pnl += realized_pnl
                self.logger().info(f"Buy order filled. Realized PnL from previous sell: {realized_pnl}")
            else:
                # We're adding to a long position, no realized PnL yet
                self.logger().info(f"Buy order filled. Adding to long position. No realized PnL yet.")

            self.logger().info(
                f"Buy order filled. Position size: {self.position_size}, Last buy price: {self.last_buy_price}"
            )

        elif trade_type == TradeType.SELL:
            # For sell orders, track the sell price and update position
            self.last_sell_price = weighted_price
            self.position_size -= total_amount
            self.sell_orders_count += 1
            self.didwe_buy = False  # Update position tracking

            # Calculate realized PnL if we're closing a long position
            if self.last_buy_price > Decimal("0"):
                # Calculate realized PnL from the previous buy
                realized_pnl = (weighted_price - self.last_buy_price) * total_amount
                self.realized_pnl += realized_pnl
                self.logger().info(f"Sell order filled. Realized PnL from previous buy: {realized_pnl}")
            else:
                # We're adding to a short position, no realized PnL yet
                self.logger().info(f"Sell order filled. Adding to short position. No realized PnL yet.")

            self.logger().info(
                f"Sell order filled. Position size: {self.position_size}, Last sell price: {self.last_sell_price}"
            )

        # Update total PnL
        self.pnl = self.realized_pnl + self.unrealized_pnl
        self.logger().info(
            f"Total PnL updated: {self.pnl} (Realized: {self.realized_pnl}, Unrealized: {self.unrealized_pnl})"
        )

        # Update trading state - Modified to ensure we can trade after a complete round-trip
        self.cnt_orders += 1
        if self.cnt_orders >= 2:  # Changed from == to >= for safety
            self.can_we_trade = True
            self.cnt_orders = 0
            self.logger().info("Round-trip trade completed. Ready for new trades.")

    def create_proposal(self) -> List[OrderCandidate]:
        ref_price = self.connectors[self.exchange].get_price_by_type(self.trading_pair, self.price_source)

        candles_df = self.get_candles_with_features()
        if candles_df is None:
            self.logger().warning("Skipping proposal creation due to missing candle data.")
            return []

        # Calculate the spread based on the depth ratio
        depth_ratio = candles_df["Depth"].iloc[-1]
        ema_50 = candles_df["EMA_50"].iloc[-1]
        rsi = candles_df["RSI"].iloc[-1]
        rsi_factor = (rsi - 50) / 50
        ema_50_factor = 0
        if ema_50 > ref_price:
            ema_50_factor = -1
        else:
            ema_50_factor = 1
        volatility = candles_df["Volatility"].iloc[-1]

        # Calculate alpha using all factors
        alpha = 3 * depth_ratio + ema_50_factor + rsi_factor
        self.logger().info(f"alpha: {alpha}")

        # Log current position and stop loss information
        self.logger().info(f"Current position: {'LONG' if self.didwe_buy else 'SHORT'}")
        self.logger().info(f"Current price: {ref_price}, Stop loss price: {self.stop_loss_price}")
        self.logger().info(
            f"Position size: {self.position_size}, Last buy price: {self.last_buy_price}, Last sell price: {self.last_sell_price}"
        )

        # Update unrealized PnL based on current position and price
        if self.position_size > Decimal("0"):  # Long position
            if self.last_buy_price > Decimal("0"):
                self.unrealized_pnl = (ref_price - self.last_buy_price) * self.position_size
        elif self.position_size < Decimal("0"):  # Short position
            if self.last_sell_price > Decimal("0"):
                self.unrealized_pnl = (self.last_sell_price - ref_price) * abs(self.position_size)
        else:
            self.unrealized_pnl = Decimal("0")

        # Update total PnL
        self.pnl = self.realized_pnl + self.unrealized_pnl
        self.logger().info(
            f"Current PnL: {self.pnl} (Realized: {self.realized_pnl}, Unrealized: {self.unrealized_pnl})"
        )

        # Check if we're making a loss and should exit immediately
        if self.position_size != Decimal("0") and self.pnl < Decimal("0"):
            self.logger().info(f"Making a loss ({self.pnl}), exiting position immediately")
            if self.position_size > Decimal("0"):  # Long position
                # Place limit sell order to exit long position
                sell_price = ref_price * (Decimal("1") - Decimal("0.001"))  # Slightly below market to ensure fill
                sell_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.SELL,
                    amount=abs(self.position_size),
                    price=sell_price,
                )
                self.logger().info(f"Placing limit sell order to exit long position at {sell_price}")
                return [sell_order]
            else:  # Short position
                # Place limit buy order to exit short position
                buy_price = ref_price * (Decimal("1") + Decimal("0.001"))  # Slightly above market to ensure fill
                buy_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.BUY,
                    amount=abs(self.position_size),
                    price=buy_price,
                )
                self.logger().info(f"Placing limit buy order to exit short position at {buy_price}")
                return [buy_order]

        # Check stop loss condition if stop_loss_price is not zero
        if self.stop_loss_price != Decimal("0"):
            if self.didwe_buy and ref_price < self.stop_loss_price:
                self.logger().info(
                    f"STOP LOSS CONDITION MET: Current price {ref_price} is below stop loss {self.stop_loss_price}"
                )
                # Place limit sell order to exit long position
                sell_price = ref_price * (Decimal("1") - Decimal("0.001"))  # Slightly below market to ensure fill
                sell_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.SELL,
                    amount=abs(self.position_size),
                    price=sell_price,
                )
                self.logger().info(f"Placing limit sell order at stop loss at {sell_price}")
                return [sell_order]
            elif not self.didwe_buy and ref_price > self.stop_loss_price:
                self.logger().info(
                    f"STOP LOSS CONDITION MET: Current price {ref_price} is above stop loss {self.stop_loss_price}"
                )
                # Place limit buy order to exit short position
                buy_price = ref_price * (Decimal("1") + Decimal("0.001"))  # Slightly above market to ensure fill
                buy_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.BUY,
                    amount=abs(self.position_size),
                    price=buy_price,
                )
                self.logger().info(f"Placing limit buy order at stop loss at {buy_price}")
                return [buy_order]

        # If we're in a position, maintain it with limit orders
        if self.position_size != Decimal("0"):
            if self.position_size > Decimal("0"):  # Long position
                # Place limit sell order to take profit
                sell_price = ref_price * (Decimal("1") + self.sell_spread)
                sell_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.SELL,
                    amount=abs(self.position_size),
                    price=sell_price,
                )
                self.logger().info(f"Maintaining long position with limit sell order at {sell_price}")
                return [sell_order]
            else:  # Short position
                # Place limit buy order to take profit
                buy_price = ref_price * (Decimal("1") - self.buy_spread)
                buy_order = OrderCandidate(
                    trading_pair=self.trading_pair,
                    is_maker=True,
                    order_type=OrderType.LIMIT,
                    order_side=TradeType.BUY,
                    amount=abs(self.position_size),
                    price=buy_price,
                )
                self.logger().info(f"Maintaining short position with limit buy order at {buy_price}")
                return [buy_order]

        # If we're not in a position, create new orders based on alpha
        if self.can_we_trade:
            self.can_we_trade = False
            depth_factor = abs(alpha)

            # Calculate spreads based on alpha
            if alpha > 0:  # Bullish signal
                # Asymmetric spreads: lower buy spread, higher sell spread when alpha > 0
                self.buy_spread = self.base_spread * (
                    Decimal("1") + Decimal("0.5") * Decimal(str(depth_factor))
                )  # Reduced multiplier for buy spread
                self.sell_spread = self.base_spread * (
                    Decimal("1") + Decimal("1.5") * Decimal(str(depth_factor))
                )  # Increased multiplier for sell spread
            else:  # Bearish signal
                # Use the same asymmetric spread logic for bearish signals
                # Higher buy spread, lower sell spread when alpha < 0
                self.buy_spread = self.base_spread * (
                    Decimal("1") + Decimal("1.5") * Decimal(str(depth_factor))
                )  # Increased multiplier for buy spread
                self.sell_spread = self.base_spread * (
                    Decimal("1") + Decimal("0.5") * Decimal(str(depth_factor))
                )  # Reduced multiplier for sell spread

            # Calculate prices with spreads
            buy_price = ref_price * (Decimal("1") - self.buy_spread)  # Buy below market
            sell_price = ref_price * (Decimal("1") + self.sell_spread)  # Sell above market

            # Set stop loss price
            if alpha > 0:  # For long positions
                # Calculate a more conservative stop loss for long positions
                # Use a percentage of the reference price that's well below the entry price
                # Add the buy spread to ensure the stop loss is not hit before the buy order
                stoploss_percentage = (
                    Decimal("0.01") + (Decimal("0.005") * Decimal(str(depth_factor))) + self.buy_spread
                )
                self.stop_loss_price = Decimal(str(ref_price * (Decimal("1") - stoploss_percentage)))
                self.logger().info(
                    f"Setting stop loss for potential long position at {self.stop_loss_price} ({(stoploss_percentage * 100):.2f}% below reference price, including buy spread)"
                )
            else:  # For short positions
                # Calculate a more conservative stop loss for short positions
                # Use a percentage of the reference price that's well ABOVE the entry price
                # Add the sell spread to ensure the stop loss is not hit before the sell order
                stoploss_percentage = (
                    Decimal("0.01") + (Decimal("0.005") * Decimal(str(depth_factor))) + self.sell_spread
                )
                self.stop_loss_price = Decimal(str(ref_price * (Decimal("1") + stoploss_percentage)))
                self.logger().info(
                    f"Setting stop loss for potential short position at {self.stop_loss_price} ({(stoploss_percentage * 100):.2f}% above reference price, including sell spread)"
                )

            # Store prices for reference
            self.last_price_immediate = buy_price
            self.last_price_not_immediate = sell_price

            # Place limit orders for both buy and sell to ensure equal number of orders
            buy_order = OrderCandidate(
                trading_pair=self.trading_pair,
                is_maker=True,
                order_type=OrderType.LIMIT,
                order_side=TradeType.BUY,
                amount=Decimal(self.order_amount),
                price=buy_price,
            )

            sell_order = OrderCandidate(
                trading_pair=self.trading_pair,
                is_maker=True,
                order_type=OrderType.LIMIT,
                order_side=TradeType.SELL,
                amount=Decimal(self.order_amount),
                price=sell_price,
            )

            self.logger().info(f"Placing limit buy order at {buy_price} and limit sell order at {sell_price}")
            return [buy_order, sell_order]

        # If we can't trade, don't place any orders
        return []

    def check_stop_loss(self):
        """Check if stop loss conditions are met and log them."""
        if self.stop_loss_price == 0:
            self.logger().info("No stop loss set yet.")
            return False

        # Check if we're in cooldown period
        current_time = time.time()
        if self.stop_loss_triggered and current_time - self.stop_loss_cooldown_time < self.stop_loss_cooldown_period:
            self.logger().info(
                f"Stop loss cooldown period active. {int(self.stop_loss_cooldown_period - (current_time - self.stop_loss_cooldown_time))} seconds remaining."
            )
            return False

        current_price = self.connectors[self.exchange].get_price_by_type(self.trading_pair, self.price_source)

        # For LONG positions: exit if price falls below stop loss
        if self.position_size > 0:
            self.logger().info(f"STOP LOSS CHECK - Position: LONG")
            self.logger().info(
                f"STOP LOSS CHECK - Current price: {current_price}, Stop loss price: {self.stop_loss_price}"
            )

            if current_price < self.stop_loss_price:
                self.logger().info(
                    f"STOP LOSS TRIGGERED - LONG position - Current price {current_price} below stop loss {self.stop_loss_price}"
                )
                self.stop_loss_triggered = True
                self.stop_loss_cooldown_time = current_time
                return True
            return False

        # For SHORT positions: exit if price rises above stop loss
        elif self.position_size < 0:
            self.logger().info(f"STOP LOSS CHECK - Position: SHORT")
            self.logger().info(
                f"STOP LOSS CHECK - Current price: {current_price}, Stop loss price: {self.stop_loss_price}"
            )

            if current_price > self.stop_loss_price:
                self.logger().info(
                    f"STOP LOSS TRIGGERED - SHORT position - Current price {current_price} above stop loss {self.stop_loss_price}"
                )
                self.stop_loss_triggered = True
                self.stop_loss_cooldown_time = current_time
                return True
            return False

        return False

    def place_hedge_order(self, order_type: TradeType, amount: Decimal, price: Decimal):
        """
        Place a hedge order to prevent unhedged positions.

        :param order_type: The type of order to place (BUY or SELL)
        :param amount: The amount to trade
        :param price: The price to place the order at
        """
        self.logger().info(f"Placing hedge {order_type} order at price {price}")

        # Set up hedging parameters
        self.pending_hedge_order = True
        self.hedge_order_time = time.time()
        self.hedge_order_type = order_type
        self.hedge_order_price = price
        self.hedge_order_amount = amount

        # Place the limit order
        hedge_order = OrderCandidate(
            trading_pair=self.trading_pair,
            is_maker=True,
            order_type=OrderType.LIMIT,
            order_side=order_type,
            amount=amount,
            price=price,
        )
        self.place_order(connector_name=self.exchange, order=hedge_order)

    def format_status(self) -> str:
        if not self.ready_to_trade:
            return "Market connectors are not ready."

        lines = []

        # Show balances
        balance_df = self.get_balance_df()
        lines.extend(["", "  Balances:"] + ["    " + line for line in balance_df.to_string(index=False).split("\n")])

        # Show PnL with more details
        lines.append("")
        lines.append("  PnL Information:")
        lines.append(f"    Current PnL: {self.pnl:.8f} USDT")
        lines.append(f"    Realized PnL: {self.realized_pnl:.8f} USDT")
        lines.append(f"    Unrealized PnL: {self.unrealized_pnl:.8f} USDT")
        lines.append(f"    Position Size: {self.position_size:.8f} ETH")
        lines.append(f"    Last Buy Price: {self.last_buy_price:.8f} USDT")
        lines.append(f"    Last Sell Price: {self.last_sell_price:.8f} USDT")
        lines.append(f"    Buy Orders: {self.buy_orders_count}")
        lines.append(f"    Sell Orders: {self.sell_orders_count}")
        lines.append(f"    Total Orders: {self.buy_orders_count + self.sell_orders_count}")

        # Show hedging information
        if self.pending_hedge_order:
            lines.append("")
            lines.append("  Hedging Information:")
            lines.append(f"    Pending Hedge Order: {self.hedge_order_type}")
            lines.append(f"    Hedge Order Price: {self.hedge_order_price}")
            lines.append(f"    Time Elapsed: {time.time() - self.hedge_order_time:.1f} seconds")
            lines.append(f"    Timeout: {self.hedge_timeout} seconds")

        # Show active orders
        try:
            orders_df = self.active_orders_df()
            lines.extend(
                ["", "  Active Orders:"] + ["    " + line for line in orders_df.to_string(index=False).split("\n")]
            )
        except ValueError:
            lines.append("")
            lines.append("  No active maker orders.")

        # Market metrics
        candles_df = self.get_candles_with_features()
        ref_price = self.connectors[self.exchange].get_price_by_type(self.trading_pair, self.price_source)
        if candles_df is not None and not candles_df.empty:
            latest_rsi = candles_df["RSI"].iloc[-1]
            latest_ema = candles_df["EMA_50"].iloc[-1]
            latest_volatility = candles_df["Volatility"].iloc[-1]
            latest_depth = candles_df["Depth"].iloc[-1]

            # Calculate current alpha
            rsi_factor = (latest_rsi - 50) / 50
            ema_50_factor = 1 if latest_ema > ref_price else -1
            current_alpha = 3 * latest_depth + ema_50_factor + rsi_factor

            lines.extend(
                [
                    "\n----------------------------------------------------------------------\n",
                    "  Market Metrics:",
                    f"    Current Price   : {ref_price:.4f}",
                    f"    RSI             : {latest_rsi:.2f}",
                    f"    EMA-50          : {latest_ema:.4f}",
                    f"    Volatility (NATR): {latest_volatility:.4f}",
                    f"    Depth            : {latest_depth:.4f}",
                    f"    Alpha            : {current_alpha:.4f}",
                    f"    Buy Spread      : {self.buy_spread * 100:.2f}%",
                    f"    Sell Spread     : {self.sell_spread * 100:.2f}%",
                ]
            )

            # Recent candle data
            lines.extend(
                ["\n----------------------------------------------------------------------\n", "  Recent Candles:", ""]
            )
            lines.extend(["    " + line for line in candles_df.tail().iloc[::-1].to_string(index=False).split("\n")])
        else:
            lines.append("")
            lines.append("  Candle data is not available yet.")

        return "\n".join(lines)
