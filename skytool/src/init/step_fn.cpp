#include <unistd.h>
// Debug only: name the step, then wait so the logger can save it before a freeze.
static void SkyStep(const char* what) {
    LOG(ERROR) << "sky: step " << what;
    usleep(100000);  // the logger looks every 10 ms
}

