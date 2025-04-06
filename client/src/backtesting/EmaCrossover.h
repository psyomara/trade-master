#pragma once
#include <imgui.h>
#include <chrono>
#include <string>
#include <ta_libc.h>
#include <vector>
#include <stdexcept>
#include "../common/ChartDataStruct.h"
#include "../network/WebSocketHandler.h"

class EmaCrossoverStrategy
{
private:
    WebSocketHandler &ws_client;
    int short_ema;
    int long_ema;
    std::string selected_instrument;
    std::string selected_interval;
    int duration_in_days;

    ChartData chart_data;

    std::vector<double> CalculateEMA(const std::vector<double> &data, int period)
    {
        int outBegIdx, outNBElement;
        std::vector<double> ema(data.size());

        TA_RetCode retCode = TA_MA(0, data.size() - 1, data.data(), period, TA_MAType_EMA, &outBegIdx, &outNBElement, ema.data());
        if (retCode != TA_SUCCESS)
        {
            throw std::runtime_error("Error calculating EMA");
        }

        return std::vector<double>(ema.begin() + outBegIdx, ema.begin() + outBegIdx + outNBElement);
    }

public:
    EmaCrossoverStrategy(WebSocketHandler &ws_client, int short_ema, int long_ema, const std::string &selected_instrument, const std::string &selected_interval, int duration_in_days)
        : ws_client(ws_client), short_ema(short_ema), long_ema(long_ema), selected_instrument(selected_instrument), selected_interval(selected_interval), duration_in_days(duration_in_days)
    {
        TA_Initialize();
        std::cout << "TA_Lib initialized." << std::endl;
    }

    ~EmaCrossoverStrategy()
    {
        TA_Shutdown();
    }

    std::array<double, 3> RunBacktest()
    {
        std::cout << "\nBacktesting strategy: EMA Crossover" << std::endl;
        std::cout << "Short EMA: " << short_ema << ", Long EMA: " << long_ema << std::endl;
        std::cout << "Instrument: " << selected_instrument << ", Interval: " << selected_interval << ", Duration: " << duration_in_days << " days" << std::endl;

        nlohmann::json chart_data_json = ws_client.GetBTChartData();
        chart_data = ChartData(chart_data_json, selected_instrument);

        // Check if we have enough data for calculation
        if (chart_data.close.empty())
        {
            throw std::runtime_error("No data available for backtesting");
        }

        if (chart_data.close.size() <= std::max(short_ema, long_ema))
        {
            throw std::runtime_error("Insufficient data for selected EMA periods");
        }

        std::vector<double> ema_short = CalculateEMA(chart_data.close, short_ema);
        std::vector<double> ema_long = CalculateEMA(chart_data.close, long_ema);

        // Ensure the EMA vectors are not empty
        if (ema_short.empty() || ema_long.empty())
        {
            throw std::runtime_error("Failed to calculate EMA values");
        }

        // Create signals vector with proper size
        std::vector<double> signals(chart_data.close.size(), 0.0); // 1 for buy, -1 for sell, 0 for hold

        // Find the starting index after both EMAs are valid
        size_t start_index = std::max(ema_short.size(), ema_long.size());
        if (start_index >= chart_data.close.size())
        {
            start_index = chart_data.close.size() - 1;
        }

        // Make sure we don't try to access ema_short[i-1] or ema_long[i-1] when i is 0
        for (size_t i = 1; i < std::min(ema_short.size(), ema_long.size()); ++i)
        {
            if (ema_short[i] > ema_long[i] && ema_short[i - 1] <= ema_long[i - 1])
            {
                signals[i] = 1.0; // Buy signal
            }
            else if (ema_short[i] < ema_long[i] && ema_short[i - 1] >= ema_long[i - 1])
            {
                signals[i] = -1.0; // Sell signal
            }
        }

        // Calculate performance metrics, assume we start with 1000 USD
        double initial_investment = 1000.0;
        double current_investment = initial_investment;

        double shares = 0.0;
        for (size_t i = 0; i < signals.size(); ++i)
        {
            // Make sure we don't go out of bounds on chart_data.close
            if (i >= chart_data.close.size())
            {
                break;
            }

            if (signals[i] == 1.0) // Buy signal
            {
                // Avoid division by zero
                if (chart_data.close[i] > 0)
                {
                    shares = current_investment / chart_data.close[i];
                    current_investment = 0.0;
                }
            }
            else if (signals[i] == -1.0) // Sell signal
            {
                current_investment = shares * chart_data.close[i];
                shares = 0.0;
            }
        }

        // Final position value
        if (shares > 0.0 && !chart_data.close.empty()) // If we still hold shares, calculate their value
        {
            current_investment = shares * chart_data.close.back();
            shares = 0.0;
        }
        double cagr = std::pow((current_investment / initial_investment), (360.0 / duration_in_days)) - 1.0;
        cagr *= 100.0;

        std::cout << "Initial Investment: " << initial_investment << std::endl;
        std::cout << "Net Profit: " << current_investment - initial_investment << std::endl;
        std::cout << "CAGR: " << cagr << "%" << std::endl;

        return {initial_investment, current_investment - initial_investment, cagr};
    }
};
