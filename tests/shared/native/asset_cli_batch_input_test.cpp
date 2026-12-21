#include "cli/AssetBatchInput.h"
#include <cassert>
#include <iostream>
#include <sstream>

namespace
{
    std::vector<std::string> Parse(const std::string& Text)
    {
        std::istringstream Input(Text);
        return AssetBatchInput::ReadNames(Input);
    }
    template<class F> void Reject(F Action)
    {
        bool Rejected = false;
        try { Action(); } catch (const std::exception&) { Rejected = true; }
        assert(Rejected);
    }
}

int main()
{
    using namespace AssetBatchInput;
    using nlohmann::json;
    const auto Names = Parse(R"(["p7_mou_clock_wall","p7_mou_clock_wall","P7_mou_clock_wall","*map_12.map_model","name with spaces","\u03b1"])");
    assert(Names.size() == 5 && Names[0] == "p7_mou_clock_wall" && Names[1] == "P7_mou_clock_wall");
    assert(Names[2] == "*map_12.map_model" && Names[3] == "name with spaces" && Names[4] == "\xce\xb1");
    std::vector<std::string> Placed;
    for (size_t Index = 0; Index < 1482; ++Index) Placed.push_back("placed_model_" + std::to_string(Index));
    assert(Parse(json(Placed).dump()) == Placed);
    Reject([] { ReadNamesFile(""); });
    for (const auto* Bad : {"", "null", "{}", "\"name\"", "[]", "[1]", "[true]", "[null]", "[{}]", "[[]]",
        "[\"\"]", "[\"   \"]", "[\"a\\u0000b\"]", "[\"a\\nb\"]", "[\"x\",]", "[\"x\"] trailing", "[\"x\"] [\"y\"]"})
        Reject([&] { Parse(Bad); });
    Reject([] { Parse(std::string(10000, '[') + std::string(10000, ']')); });
    Reject([] { Parse(std::string("[\"") + char(0xff) + "\"]"); });
    assert(Parse(json({std::string(MaxNameBytes, 'x')}).dump()).front().size() == MaxNameBytes);
    Reject([] { Parse(json({std::string(MaxNameBytes + 1, 'x')}).dump()); });
    const auto Many = json(std::vector<std::string>(MaxNames, "same")).dump();
    assert(Parse(Many).size() == 1); // Entries bounded before coalescing duplicates.
    Reject([] { Parse(json(std::vector<std::string>(MaxNames + 1, "same")).dump()); });
    const auto Small = std::string("[\"x\"]");
    assert(Parse(Small + std::string(MaxFileBytes - Small.size(), ' ')).size() == 1);
    Reject([&] { Parse(Small + std::string(MaxFileBytes - Small.size() + 1, ' ')); });
    std::istringstream Broken("[]"); Broken.setstate(std::ios::badbit);
    Reject([&] { ReadNames(Broken); });
    ValidateSelector("export", true, false);
    ValidateSelector("list", true, false);
    ValidateSelector("preview", false, false);
    for (const auto* Action : {"preview", "capabilities", "export-map", "export-splines", "help"})
        Reject([&] { ValidateSelector(Action, true, false); });
    for (const auto* Action : {"export", "list"})
        Reject([&] { ValidateSelector(Action, true, true); });

    const auto Missing = (std::numeric_limits<size_t>::max)();
    const auto Groups = SelectModels({
        {"p7_mou_clock_wall", {10, 0, false, false, false}}, // placeholder
        {"p7_mou_clock_wall", {30, 1, true, false, true}},
        {"p7_mou_clock_wall", {40, 2, true, true, false}}, // exported wins
        {"p7_mou_clock_wall_hour_hand", {50, 3, true, false, false}},
        {"p7_mou_clock_wall_hour_hand", {60, 4, true, false, true}}, // loaded beats error
        {"P7_mou_clock_wall", {70, 5, true, false, true}}, // exact-case identity
        {"missing", {80, 6, false, false, false}},
        {"missing", {90, 7, false, false, false}},
        {"alias", {100, 8, true, false, true}},
        {"alias", {100, 9, true, false, true}}});
    assert(Groups.size() == 5);
    assert(Groups[0].Selected == 2 && Groups[0].Candidates.size() == 3);
    assert(Groups[1].Selected == 4 && Groups[1].Candidates.size() == 2);
    assert(Groups[2].Selected == 5 && Groups[3].Selected == Missing && Groups[4].Selected == 8);
    assert(SelectModels({{"x", {20, 0, true, false, true}}, {"x", {10, 1, true, false, true}}})[0].Selected == 1);

    // Snapshot directory matches the actual ExportJsonBatchModel filesystem boundary.
    assert(ModelDirectory("p7_mou_clock_wall") == "p7_mou_clock_wall");
    assert(ModelDirectory("*map_12.map_model") == "map_12");
    assert(ModelDirectory("%2amap_12.map_model") == "map_12");
    assert(ModelDirectory("dir/name") == "dir%2Fname");
    for (const auto* Bad : {"", ".", ".."}) Reject([&] { ModelDirectory(Bad); });
    std::cout << "PASS: bounded JSON/UTF-8, exact names, selector conflicts, duplicate policy/evidence, per-model scope\n";
}
