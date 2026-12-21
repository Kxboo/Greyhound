#pragma once

#include <string>

enum class FindGameResult;

namespace AssetCli
{
    // Runs the headless, agent-facing asset command. argv[1] must be "assets".
    int Run(int argc, char** argv);
}

// The game attach of the headless commands (assets, superterrain, placements).
// A normal run attaches, works and lets go. Under `Greyhound.exe serve` one attach is kept from command to command:
// the attach, the name database (about a million names) and the asset list are what took ~30 s of every call.
// It is made again only when the game is gone or a setting the asset load reads has changed.
namespace CliGame
{
    FindGameResult Attach();
    void Release();                 // lets go, unless serving (then the attach is kept for the next command)
    void ForceRelease();            // lets go, always
    void SetServing(bool Serving);
    bool Serving();
    bool LastAttachReused();        // did the last Attach() use the kept attach
    double LastAttachSeconds();     // how long the last Attach() took (0 when it was reused)
    int AttachCount();              // attaches made by this process
    std::string LoadKey();          // the settings the asset load depends on, as one text
}
