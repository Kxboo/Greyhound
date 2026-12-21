#define NOMINMAX
#include <Windows.h>
#include "shared/CWRadiantExport.h"
#include <cassert>
#include <iostream>
int main() {
    using nlohmann::json;
    json Result{{"status","staged_for_review"},{"counts",json::object()},{"report","D:/review/report.json"},{"review","D:/review/review.html"}};
    assert(CWRadiantExport::PortReviewComplete(0,Result));
    assert(!CWRadiantExport::PortReviewComplete(1,Result));
    for(const char* Status:{"failed","error","","unknown"}) {auto R=Result;R["status"]=Status;assert(!CWRadiantExport::PortReviewComplete(0,R));}
    for(const char* Key:{"status","counts","report","review"}) {auto R=Result;R.erase(Key);assert(!CWRadiantExport::PortReviewComplete(0,R));}
    auto Bad=Result;Bad["counts"]=1;assert(!CWRadiantExport::PortReviewComplete(0,Bad));
    Bad=Result;Bad["report"]="";assert(!CWRadiantExport::PortReviewComplete(0,Bad));
    Bad=Result;Bad["status"]=true;assert(!CWRadiantExport::PortReviewComplete(0,Bad));
    assert(!CWRadiantExport::PortReviewComplete(0,json::array()));
    assert(CWRadiantExport::Quote(L"D:\\spaces here\\") == L"\"D:\\spaces here\\\\\"");
    std::cout << "Port material review result validation passed\n";
}
