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

        return ema;
    }

public:
    EmaCrossoverStrategy(WebSocketHandler &ws_client, int short_ema, int long_ema, const std::string &selected_instrument, const std::string &selected_interval, int duration_in_days)
        : ws_client(ws_client), short_ema(short_ema), long_ema(long_ema), selected_instrument(selected_instrument), selected_interval(selected_interval), duration_in_days(duration_in_days)
    {
        TA_Initialize();
        std::cout << "\nTA_Lib initialized." << std::endl;
    }

    ~EmaCrossoverStrategy()
    {
        TA_Shutdown();
    }

    std::array<double, 3> RunBacktest(std::vector<double> &investments)
    {
        std::cout << "\nBacktesting strategy: EMA Crossover" << std::endl;
        std::cout << "Short EMA: " << short_ema << ", Long EMA: " << long_ema << std::endl;
        std::cout << "Instrument: " << selected_instrument << ", Interval: " << selected_interval << ", Duration: " << duration_in_days << " days" << std::endl;

        nlohmann::json chart_data_json = ws_client.GetBTChartData();
        chart_data = ChartData(chart_data_json, selected_instrument);

        if (chart_data.close.empty())
        {
            throw std::runtime_error("No data available for backtesting");
        }

        if (chart_data.close.size() < std::max(short_ema, long_ema))
        {
            throw std::runtime_error("Insufficient data for selected EMA periods");
        }

        std::vector<double> ema_short = CalculateEMA(chart_data.close, short_ema);
        std::vector<double> ema_long = CalculateEMA(chart_data.close, long_ema);

        if (ema_short.empty() || ema_long.empty())
        {
            throw std::runtime_error("Failed to calculate EMA values");
        }

        std::vector<double> signals(chart_data.close.size(), 0.0); // 1 for buy, -1 for sell, 0 for hold

        size_t start_index = std::max(short_ema, long_ema);

        for (size_t i = start_index; i < chart_data.close.size(); ++i)
        {
            if (ema_short[i] > ema_long[i] && ema_short[i - 1] <= ema_long[i - 1])
            {
                signals[i] = 1.0;
            }
            else if (ema_short[i] < ema_long[i] && ema_short[i - 1] >= ema_long[i - 1])
            {
                signals[i] = -1.0;
            }
        }

        double initial_investment = 100.0;
        double current_investment = initial_investment;
        double shares = 0.0;

        investments.resize(chart_data.close.size());

        for (size_t i = 0; i < chart_data.close.size(); ++i)
        {
            if (signals[i] == 1.0) // Buy signal
            {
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
            investments[i] = current_investment + shares * chart_data.close[i] - 100;
        }
        current_investment = shares * chart_data.close.back() + current_investment;
        shares = 0.0;

        double cagr = std::pow((current_investment / initial_investment), (360.0 / duration_in_days)) - 1.0;
        cagr *= 100.0;

        std::cout << "Initial Investment: " << initial_investment << std::endl;
        std::cout << "Net Profit: " << current_investment - initial_investment << std::endl;
        std::cout << "CAGR: " << cagr << "%" << std::endl;

        return {initial_investment, current_investment - initial_investment, cagr};
    }
};
