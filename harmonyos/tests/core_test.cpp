#include "core.h"
#include <iostream>

int main()
{
    std::cout << mw::versions() << std::endl;
    return mw::versions().find("libFLAC 1.5.0") == 0 ? 0 : 1;
}
