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
    EmaCrossoverStrategy(WebSocketHandler &ws_client, int short_ema, int long_ema, const std::string &selected_instrument, const std::string &selected_interval)
        : ws_client(ws_client), short_ema(short_ema), long_ema(long_ema), selected_instrument(selected_instrument), selected_interval(selected_interval)
    {
        TA_Initialize();
        std::cout << "TA_Lib initialized." << std::endl;
    }

    ~EmaCrossoverStrategy()
    {
        TA_Shutdown();
    }

    void RunBacktest()
    {
        // throw std::runtime_error("Backtest not implemented yet.");

        std::cout << "\nBacktesting strategy: EMA Crossover" << std::endl;
        std::cout << "Short EMA: " << short_ema << ", Long EMA: " << long_ema << std::endl;
        std::cout << "Instrument: " << selected_instrument << ", Interval: " << selected_interval << std::endl;

        nlohmann::json chart_data_json = ws_client.GetBTChartData();
        chart_data = ChartData(chart_data_json, selected_instrument);
    }
};
