#!/usr/bin/env python3
"""Upravi zdrojaky GNU bash na lsh (Lux Shell).

  apply-lsh.py BASH_SRC_DIR LSH_VERSION

Kazda zmena musi v souboru najit presne jedno misto, jinak skript skonci
chybou (napr. po aktualizaci bashe, kdy je potreba upravy zkontrolovat).
"""
import pathlib
import sys

src = pathlib.Path(sys.argv[1])
version = sys.argv[2]


def edit(name, old, new, count=1):
    path = src / name
    text = path.read_text()
    found = text.count(old)
    if found != count:
        sys.exit(f"apply-lsh: {name}: expected {count}x {old!r}, found {found}x")
    path.write_text(text.replace(old, new))


# Jen jmeno lsh zapina rozsireni a soubory LuxOS; bash, sh a rbash drzi chovani GNU Bash.
edit("config-top.h", '#define DEFAULT_BASHRC "~/.bashrc"',
     f'#define DEFAULT_BASHRC "~/.bashrc"\n#define LSH_VERSION "{version}"')
edit("config-top.h", '/* #define SYS_BASHRC "/etc/bash.bashrc" */',
     '#define SYS_BASHRC "/etc/bash.bashrc"')
edit("config-top.h", '/* #define SYS_BASH_LOGOUT "/etc/bash.bash_logout" */',
     '#define SYS_BASH_LOGOUT "/etc/bash.bash_logout"')
edit("shell.h", "extern char *shell_name;", "extern char *shell_name;\nextern int lsh_mode;")
edit("shell.c", "char *shell_name = (char *)NULL;", "char *shell_name = (char *)NULL;\nint lsh_mode;")
edit("shell.c", "  if (shell_name[0] == 's' && shell_name[1] == 'h' && shell_name[2] == '\\0')",
     '  lsh_mode = STREQ (shell_name, "lsh");\n\n'
     "  if (shell_name[0] == 's' && shell_name[1] == 'h' && shell_name[2] == '\\0')")
edit("shell.c", '"~/.bash_profile"', 'lsh_mode ? "~/.lsh_profile" : "~/.bash_profile"')
edit("shell.c", '"~/.bash_login"', 'lsh_mode ? "~/.lsh_login" : "~/.bash_login"')
edit("shell.c", "execute_bashrc_file (void)\n{\n#ifdef SYS_BASHRC",
     'execute_bashrc_file (void)\n{\n  if (lsh_mode)\n    maybe_execute_file ("/etc/lsh/lshrc", 1);\n#ifdef SYS_BASHRC\n  else')
edit("shell.c", "maybe_execute_file (DEFAULT_BASHRC, 1);",
     'maybe_execute_file (lsh_mode ? "~/.lshrc" : DEFAULT_BASHRC, 1);')
edit("shell.c", "      /* We don't execute .bashrc for login shells. */\n      no_rc++;\n",
     "      if (lsh_mode == 0)\n        no_rc++;\n")
edit("shell.c", "\t  /* We don't execute .bashrc for login shells. */\n\t  no_rc++;\n",
     "\t  if (lsh_mode == 0)\n\t    no_rc++;\n")
edit("bashhist.c", '"~/.bash_history"', '(lsh_mode ? "~/.lsh_history" : "~/.bash_history")')
edit("builtins/exit.def", '"~/.bash_logout"', 'lsh_mode ? "~/.lsh_logout" : "~/.bash_logout"')
edit("builtins/exit.def", "      maybe_execute_file (SYS_BASH_LOGOUT, 1);",
     "      if (lsh_mode == 0)\n        maybe_execute_file (SYS_BASH_LOGOUT, 1);")

# Uklid relace LSL pri ukonceni shellu
edit("shell.c", "exit_shell (int s)\n{\n",
     "exit_shell (int s)\n{\n  extern void lsh_lsl_cleanup (void);\n  if (lsh_mode)\n    lsh_lsl_cleanup ();\n")

# Verze a dostupnost vestaveneho prikazu about podle nazvu shellu.
edit("version.c", "extern char *shell_name;", "extern char *shell_name;\nextern int lsh_mode;")
edit("support/bashversion.c", 'char *shell_name = "bash";', 'char *shell_name = "bash";\nint lsh_mode;')
edit("version.c", '  printf (_("GNU bash, version %s (%s)\\n"), shell_version_string (), MACHTYPE);',
     '  if (lsh_mode)\n'
     '    printf ("lsh (Lux Shell) %s, based on GNU bash %s (%s)\\n", LSH_VERSION, shell_version_string (), MACHTYPE);\n'
     '  else\n'
     '    printf (_("GNU bash, version %s (%s)\\n"), shell_version_string (), MACHTYPE);')
edit("variables.c", '  bind_variable ("BASH_VERSION", shell_version_string (), 0);\n',
     '  bind_variable ("BASH_VERSION", shell_version_string (), 0);\n'
     '  if (lsh_mode)\n    bind_variable ("LSH_VERSION", LSH_VERSION, 0);\n')
edit("shell.c", "  initialize_shell_builtins ();\n",
     '  initialize_shell_builtins ();\n'
     '  if (lsh_mode == 0)\n'
     '    builtin_address_internal ("about", 1)->flags &= ~BUILTIN_ENABLED;\n')

# Radky LSL predat lsl jeste pred parserem (readline i eval z ble.sh)
edit("parse.y", "#endif /* HISTORY */\n\n      if (shell_input_line)\n",
     "#endif /* HISTORY */\n\n"
     "      /* lsh: radek LSL na zacatku prikazu prepsat na lsl-session run '...' */\n"
     "      if (lsh_mode && shell_input_line && current_command_line_count == 1 && shell_eof_token == 0 &&\n"
     "\t  need_here_doc == 0 && current_delimiter (dstack) == 0)\n"
     "\t{\n"
     "\t  extern char *lsh_lsl_rewrite (const char *);\n"
     "\t  char *lsh_line = lsh_lsl_rewrite (shell_input_line);\n"
     "\t  if (lsh_line)\n"
     "\t    {\n"
     "\t      free (shell_input_line);\n"
     "\t      shell_input_line = lsh_line;\n"
     "\t      shell_input_line_len = strlen (shell_input_line);\n"
     "\t      shell_input_line_size = shell_input_line_len;\n"
     "\t      set_line_mbstate ();\n"
     "\t    }\n"
     "\t}\n\n"
     "      if (shell_input_line)\n")
# ./skript.lsl spustit pres lsl
edit("execute_cmd.c", "  SETOSTYPE (0);\t\t/* Some systems use for USG/POSIX semantics */\n  execve (command, args, env);\n",
     "  {\n"
     "    extern void lsh_exec_lsl_script (char *, char **, char **);\n"
     "    if (lsh_mode)\n      lsh_exec_lsl_script (command, args, env);\n"
     "  }\n"
     "  SETOSTYPE (0);\t\t/* Some systems use for USG/POSIX semantics */\n  execve (command, args, env);\n")

# Vestaveny prikaz about
edit("builtins/Makefile.in", "\t  $(srcdir)/times.def ", "\t  $(srcdir)/about.def $(srcdir)/times.def ")
edit("builtins/Makefile.in", "\tsuspend.o test.o times.o ", "\tsuspend.o test.o about.o times.o ")
edit("builtins/Makefile.in", "times.o: times.def\n", "times.o: times.def\nabout.o: about.def\n")
