#include <signal.h>
#include "base.h"
int racer(int, char **);
int main(int count, char **args) {
    signal(SIGPIPE, SIG_IGN);
    /* Holding a folder against other opens, and the wait for one, are Windows' (sharing modes); Linux has neither. */
    if (count >= 2 && (same(args[1], "--hold") || same(args[1], "--retry-probe"))) return 104;
    return racer(count, args);
}
