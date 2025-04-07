#pragma once
#include <imgui.h>
#include <chrono>
#include <string>
#include <thread>
#include <stdexcept>
#include "../../common/BaseRenderer.h"
#include "../../utils/layout/ThemeUI.h"
#include "../../network/WebSocketHandler.h"
#include "../../backtesting/EmaCrossover.h"
#include "../../backtesting/Nebula.h"

#define COLOR 1
#define NO_COLOR 0

class BackTestingRenderer : public BaseRenderer
{
private:
    WebSocketHandler &ws_client;
    static constexpr int REFRESH_INTERVAL = 10;
    std::chrono::system_clock::time_point last_refresh;
    ChartData chart_data;

    enum class BacktestState
    {
        Idle,
        Running,
        Completed,
        Error
    };
    std::atomic<BacktestState> current_state = BacktestState::Idle;

    int selected_instrument = 0;
    int selected_strategy = 0;
    int duration_in_days = 180;
    int selected_interval = 10;

    std::array<int, 4> prev_selection = {0, 0, 0, 0};

    int short_ema = 10;
    int long_ema = 21;
    int rsi_period = 14;

    const char *instruments[2] = {"BTC-PERPETUAL", "ETH-PERPETUAL"};
    const char *strategies[5] = {"EMA Crossover", "Nebula", "RSI", "Mean Reversion", "Volatility Breakout"};
    const char *intervals[12] = {"1", "3", "5", "10", "15", "30", "60", "120", "180", "360", "720", "1D"};

    std::array<double, 3> backtest_result = {0.0, 0.0, 0.0}; // initial investment, net profit, CAGR
    std::vector<double> backtest_investments;

    void RunEmaBacktest()
    {
        FetchData();
        while (!ws_client.IsBTChartDataReady())
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
        if (current_state.load() == BacktestState::Idle || current_state.load() == BacktestState::Completed)
        {
            current_state.store(BacktestState::Running);
            EmaCrossoverStrategy strategy(ws_client, short_ema, long_ema, instruments[selected_instrument], intervals[selected_interval], duration_in_days);
            try
            {
                backtest_result = strategy.RunBacktest(backtest_investments);
                current_state.store(BacktestState::Completed);
            }
            catch (const std::exception &e)
            {
                std::cerr << "Error: " << e.what() << std::endl;
                current_state.store(BacktestState::Error);
            }
        }
    }

    void RunNebulaBacktest()
    {
        FetchData();
        while (!ws_client.IsBTChartDataReady())
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
        if (current_state.load() == BacktestState::Idle || current_state.load() == BacktestState::Completed)
        {
            current_state.store(BacktestState::Running);
            Nebula strategy(ws_client, short_ema, long_ema, instruments[selected_instrument], intervals[selected_interval],
                            duration_in_days, rsi_period);
            try
            {
                backtest_result = strategy.RunBacktest();
                current_state.store(BacktestState::Completed);
            }
            catch (const std::exception &e)
            {
                std::cerr << "Error: " << e.what() << std::endl;
                current_state.store(BacktestState::Error);
            }
        }
    }

public:
    BackTestingRenderer(WebSocketHandler &ws_client) : ws_client(ws_client)
    {
        FetchData();
        std::cout << "Backtesting strategy initialized." << std::endl;
    }

    void FetchData() override
    {
        if (prev_selection[0] == selected_instrument && prev_selection[1] == selected_strategy && prev_selection[2] == duration_in_days && prev_selection[3] == selected_interval)
            return;
        time_t now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
        time_t start_time = now - duration_in_days * 24 * 60 * 60;
        ws_client.FetchBTChartData(instruments[selected_instrument], start_time * 1000, now * 1000, intervals[selected_interval]);
        prev_selection = {selected_instrument, selected_strategy, duration_in_days, selected_interval};
    }

    void Render() override
    {
        ImGui::Begin("Back Testing", nullptr, ImGuiWindowFlags_NoCollapse);

        ImGui::SetNextItemWidth(120);
        ImGui::Combo("Instrument", &selected_instrument, instruments, IM_ARRAYSIZE(instruments));
        ImGui::SetNextItemWidth(120);
        ImGui::Combo("Strategy", &selected_strategy, strategies, IM_ARRAYSIZE(strategies));

        ImGui::SeparatorText("Backtest Parameters");

        ImGui::SetNextItemWidth(80);
        ImGui::InputInt("Duration (days)", &duration_in_days);
        if (duration_in_days < 5)
            duration_in_days = 5;

        ImGui::SetNextItemWidth(80);
        ImGui::Combo("Interval (min)", &selected_interval, intervals, IM_ARRAYSIZE(intervals));

        ImGui::SeparatorText("Strategy Parameters");

        BacktestState state = current_state.load(std::memory_order_relaxed);

        switch (selected_strategy)
        {
        case 0: // EMA Crossover
        {
            ImGui::SetNextItemWidth(80);
            ImGui::InputInt("Short EMA", &short_ema);
            if (ImGui::IsItemHovered())
            {
                ImGui::BeginTooltip();
                ImGui::Text(("Over interval: " + std::string(intervals[selected_interval]) + " min x " + std::to_string(short_ema)).c_str());
                ImGui::EndTooltip();
            }
            if (short_ema < 1)
                short_ema = 1;

            ImGui::SetNextItemWidth(80);
            ImGui::InputInt("Long EMA", &long_ema);
            if (ImGui::IsItemHovered())
            {
                ImGui::BeginTooltip();
                ImGui::Text(("Over interval: " + std::string(intervals[selected_interval]) + " min x " + std::to_string(long_ema)).c_str());
                ImGui::EndTooltip();
            }
            if (long_ema < 1)
                long_ema = 1;

            if (long_ema <= short_ema)
                long_ema = short_ema + 1;

            ImGui::Dummy(ImVec2(0.0f, 5.0f));
            if (state != BacktestState::Running)
            {
                if (ImGui::Button("Start Backtest", ImVec2(150, 0)))
                {
                    RunEmaBacktest();
                }
            }

            switch (state)
            {
            case BacktestState::Running:
                ImGui::TextColored(ImVec4(1.0f, 1.0f, 0.0f, 1.0f), "Backtest is running...");
                break;
            case BacktestState::Completed:
            {
                ImGui::TextColored(ImVec4(0.0f, 1.0f, 0.0f, 1.0f), "Backtest completed successfully!");
                ImGui::Separator();
                ImGui::Text("Net Profit:");
                ImVec4 health_color;
                if (backtest_result[1] > 0.0)
                    health_color = ImVec4(0.000f, 1.000f, 0.441f, 1.000f);
                else
                    health_color = ImVec4(0.853f, 0.050f, 0.310f, 1.000f);

                ImGui::PushStyleColor(ImGuiCol_PlotHistogram, health_color);
                ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0, 0, 0, 1));
                ImGui::ProgressBar(static_cast<float>(1),
                                   ImVec2(-1, 0),
                                   std::to_string(backtest_result[1]).c_str());
                ImGui::PopStyleColor(2);

                ImGui::Text("CAGR:");
                ImGui::PushStyleColor(ImGuiCol_PlotHistogram, health_color);
                ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0, 0, 0, 1));
                ImGui::ProgressBar(static_cast<float>(1),
                                   ImVec2(-1, 0),
                                   std::to_string(backtest_result[2]).c_str());
                ImGui::PopStyleColor(2);
            }
            break;
            case BacktestState::Error:
                ImGui::TextColored(ImVec4(1.0f, 0.0f, 0.0f, 1.0f), "An error occurred during backtesting.");
                break;
            default:
                break;
            }
            break;
        }
        break;
        case 1: // Nebula
        {
            ImGui::SetNextItemWidth(80);
            ImGui::InputInt("Short EMA", &short_ema);
            if (ImGui::IsItemHovered())
            {
                ImGui::BeginTooltip();
                ImGui::Text(("Over interval: " + std::string(intervals[selected_interval]) + " min x " + std::to_string(short_ema)).c_str());
                ImGui::EndTooltip();
            }
            if (short_ema < 1)
                short_ema = 1;

            ImGui::SetNextItemWidth(80);
            ImGui::InputInt("Long EMA", &long_ema);
            if (ImGui::IsItemHovered())
            {
                ImGui::BeginTooltip();
                ImGui::Text(("Over interval: " + std::string(intervals[selected_interval]) + " min x " + std::to_string(long_ema)).c_str());
                ImGui::EndTooltip();
            }
            if (long_ema < 2)
                long_ema = 2;

            if (long_ema <= short_ema)
                long_ema = short_ema + 1;

            ImGui::SetNextItemWidth(80);
            ImGui::InputInt("RSI Period", &rsi_period);
            if (ImGui::IsItemHovered())
            {
                ImGui::BeginTooltip();
                ImGui::Text(("Over interval: " + std::string(intervals[selected_interval]) + " min x " + std::to_string(rsi_period)).c_str());
                ImGui::EndTooltip();
            }

            ImGui::Dummy(ImVec2(0.0f, 5.0f));
            if (state != BacktestState::Running)
            {
                if (ImGui::Button("Start Backtest", ImVec2(150, 0)))
                {
                    RunNebulaBacktest();
                }
            }

            switch (state)
            {
            case BacktestState::Running:
                ImGui::TextColored(ImVec4(1.0f, 1.0f, 0.0f, 1.0f), "Backtest is running...");
                break;
            case BacktestState::Completed:
            {
                ImGui::TextColored(ImVec4(0.0f, 1.0f, 0.0f, 1.0f), "Backtest completed successfully!");
                ImGui::Separator();
                ImGui::Text("Net Profit:");
                ImVec4 health_color;
                if (backtest_result[1] > 0.0)
                    health_color = ImVec4(0.000f, 1.000f, 0.441f, 1.000f);
                else
                    health_color = ImVec4(0.853f, 0.050f, 0.310f, 1.000f);

                ImGui::PushStyleColor(ImGuiCol_PlotHistogram, health_color);
                ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0, 0, 0, 1));
                ImGui::ProgressBar(static_cast<float>(1),
                                   ImVec2(-1, 0),
                                   std::to_string(backtest_result[1]).c_str());
                ImGui::PopStyleColor(2);

                ImGui::Text("CAGR:");
                ImGui::PushStyleColor(ImGuiCol_PlotHistogram, health_color);
                ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0, 0, 0, 1));
                ImGui::ProgressBar(static_cast<float>(1),
                                   ImVec2(-1, 0),
                                   std::to_string(backtest_result[2]).c_str());
                ImGui::PopStyleColor(2);
            }
            break;
            case BacktestState::Error:
                ImGui::TextColored(ImVec4(1.0f, 0.0f, 0.0f, 1.0f), "An error occurred during backtesting.");
                break;
            default:
                break;
            }
            break;
        }
        break;
        default:
            ImGui::Spacing();
            ImGui::Text("Work in progress...");
            break;
        }

        ImGui::End();

        BacktestState status = current_state.load(std::memory_order_relaxed);
        if (status == BacktestState::Completed && !backtest_investments.empty())
        {
            ImGui::Begin("Backtest Investments Chart", nullptr, ImGuiWindowFlags_NoCollapse);
            if (ImPlot::BeginPlot("Backtest Investments", ImVec2(-1, -1), ImPlotFlags_Crosshairs))
            {
                ImPlot::SetupAxes(nullptr, nullptr, 0, ImPlotAxisFlags_AutoFit | ImPlotAxisFlags_RangeFit);
                ImPlot::SetupAxisFormat(ImAxis_Y1, "%.0f%%");
                ImPlot::SetupAxisLimitsConstraints(ImAxis_X1, 0, backtest_investments.size());
                ImPlot::SetupAxesLimits(0, backtest_investments.size(), 0, *std::max_element(backtest_investments.begin(), backtest_investments.end()) * 1.1);
                ImPlot::PlotLine("Investments", backtest_investments.data(), backtest_investments.size());
                ImPlot::EndPlot();
            }
            ImGui::End();
        }
    }

    std::string tabName() override
    {
        return "Back Testing";
    }
};
