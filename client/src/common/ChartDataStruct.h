#pragma once
#include <nlohmann/json.hpp>
#include <vector>
#include <string>

class ChartData
{
public:
    std::vector<double> ticks;
    std::vector<double> open;
    std::vector<double> high;
    std::vector<double> low;
    std::vector<double> close;
    std::vector<double> volume;
    std::string instrument;

    uint32_t y_min;
    uint32_t y_max;

    ChartData() = default;
    ChartData(const nlohmann::json &data, const std::string &instrument)
    {
        this->instrument = instrument;
        if (data.contains("ticks") && data["ticks"].is_array())
            ticks = data["ticks"].get<std::vector<double>>();
        if (data.contains("open") && data["open"].is_array())
            open = data["open"].get<std::vector<double>>();
        if (data.contains("high") && data["high"].is_array())
            high = data["high"].get<std::vector<double>>();
        if (data.contains("low") && data["low"].is_array())
            low = data["low"].get<std::vector<double>>();
        if (data.contains("close") && data["close"].is_array())
            close = data["close"].get<std::vector<double>>();
        if (data.contains("volume") && data["volume"].is_array())
            volume = data["volume"].get<std::vector<double>>();

        if (low.size() > 0 && high.size() > 0)
        {
            y_min = *std::min_element(low.begin(), low.end());
            y_max = *std::max_element(high.begin(), high.end());
        }

        if (ticks.size() > 0)
        {
            for (auto &tick : ticks)
                tick /= 1000;
        }
    }
};
