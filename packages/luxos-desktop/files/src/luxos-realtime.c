/*
 * luxos-realtime - spusti kompozitor, Dock nebo prepinac oken s prednosti na procesoru (SCHED_RR, priorita 1).
 *
 *   luxos-realtime PROGRAM [ARGUMENTY]     PROGRAM jen ze seznamu allowed[]
 *   luxos-realtime --check                 0 = spoustec jde pouzit (i bez opravneni)
 *
 * Pod zatezi (kompilace, aktualizace) cekaly snimky animaci na procesor: scx_lavd vahy cgroup a nice skoro nebere
 * v uvahu. Animace ma asi 1 ms prace na snimek, takze prednost nikoho nebrzdi.
 *
 * Opravneni: soubor ma cap_sys_nice jen jako permitted (luxos-desktop.install), program si ho zapne sam. Bez nej
 * (kontejner, kopie bez xattr, no_new_privs) se PROGRAM spusti normalne - plocha musi nabehnout vzdy. Spusteny
 * program uz opravneni nema a SCHED_RESET_ON_FORK vraci jeho potomky i vlakna (aplikace, grim) k beznemu planovani.
 * glibc u programu s opravnenim maze z prostredi LD_PRELOAD a dalsi, cizi kod tudy prednost nedostane.
 * rtkit ne: vyzaduje RLIMIT_RTTIME a pri prekroceni jadro proces zabije, u kompozitoru celou relaci.
 */
#define _GNU_SOURCE
#include <linux/capability.h>
#include <sched.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static const char *const allowed[] = {
	"/usr/bin/luxwm",
	"/usr/lib/luxos/luxos-dock",
	"/usr/lib/luxos/luxos-switcher",
};

static void
raise_priority(void)
{
	struct __user_cap_header_struct head = { _LINUX_CAPABILITY_VERSION_3, 0 };
	struct __user_cap_data_struct data[2];
	if (syscall(SYS_capget, &head, data) == 0) {
		data[0].effective |= data[0].permitted & (1u << CAP_SYS_NICE);
		syscall(SYS_capset, &head, data);
	}
	struct sched_param param = { .sched_priority = 1 };
	if (sched_setscheduler(0, SCHED_RR | SCHED_RESET_ON_FORK, &param) != 0) {
		fprintf(stderr, "luxos-realtime: no CPU priority for animations: %m\n");
	}
}

int
main(int argc, char **argv)
{
	if (argc == 2 && strcmp(argv[1], "--check") == 0) {
		return 0;
	}
	for (size_t i = 0; argc > 1 && i < sizeof(allowed) / sizeof(allowed[0]); i++) {
		if (strcmp(argv[1], allowed[i]) == 0) {
			raise_priority();
			execv(allowed[i], argv + 1);
			fprintf(stderr, "luxos-realtime: %s: %m\n", allowed[i]);
			return 127;
		}
	}
	fprintf(stderr, "luxos-realtime: usage: luxos-realtime PROGRAM [ARGUMENTS] (compositor, Dock or switcher)\n");
	return 2;
}
