#pragma once
#include <imgui.h>

class About
{
public:
    About() {}

    void Render()
    {
        ImGui::Begin("Welcome to Trade Master");
        ImGui::TextWrapped("Real-time market data and trading platform");
        ImGui::TextWrapped("Developed by: somanshurath");
        ImGui::TextWrapped("Version: 1.2.0");
        ImGui::End();
    }
};
