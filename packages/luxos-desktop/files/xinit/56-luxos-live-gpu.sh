# LuxOS - zive ISO na grafice NVIDIA Turing a novejsi (RTX 20xx, 30xx, 40xx, GTX 16xx) s ovladacem nouveau:
# aplikace kresli procesorem. 3D pres nouveau tam zamrzne celou relaci (OpenGL pres Zink nad NVK - mys se hybe,
# klavesnice ani Ctrl+Alt+F3 nereaguji) nebo kresli rozsypany obraz (starsi nvc0); overeno 2026-12-03 s Firefoxem
# na RTX 3050. Pomale, ale nic nezamrzne; ovladac NVIDIA nainstaluje az nainstalovany system (aplikace Ovladace).
# Uvitani pak ukaze varovani (LUXOS_SOFTWARE_GL=1). Nainstalovany system se nemeni.
#
# Nacita ho /etc/lightdm/Xsession (X11) a luxos-wayland-session pred spustenim programu relace.
# LUXOS_LIVE_GPU_ROOT = koren pro /run/archiso a /sys (jen testy).
luxos_gpu_root=${LUXOS_LIVE_GPU_ROOT:-}
luxos_gpu_soft=
if [ -d "$luxos_gpu_root/run/archiso" ]; then
    for luxos_gpu_dev in "$luxos_gpu_root"/sys/bus/pci/devices/*; do
        [ "$(cat "$luxos_gpu_dev/vendor" 2>/dev/null)" = 0x10de ] || continue
        case $(cat "$luxos_gpu_dev/class" 2>/dev/null) in 0x03*) ;; *) continue ;; esac
        [ "$(basename "$(readlink "$luxos_gpu_dev/driver" 2>/dev/null)")" = nouveau ] || continue
        luxos_gpu_id=$(cat "$luxos_gpu_dev/device" 2>/dev/null)
        case $luxos_gpu_id in 0x[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]) ;; *) continue ;; esac
        # 0x1e00 a vys = Turing a novejsi (stejna hranice jako luxos-hwdetect pro nvidia-open)
        [ $((luxos_gpu_id)) -ge $((0x1e00)) ] && luxos_gpu_soft=1
    done
fi
if [ -n "$luxos_gpu_soft" ]; then
    # OpenGL pres llvmpipe; Vulkan bez NVK (hry a Zink by jinak na kartu sly a zamrzly)
    export LIBGL_ALWAYS_SOFTWARE=1 VK_LOADER_DRIVERS_DISABLE='*nouveau*' LUXOS_SOFTWARE_GL=1
    dbus-update-activation-environment --systemd LIBGL_ALWAYS_SOFTWARE VK_LOADER_DRIVERS_DISABLE LUXOS_SOFTWARE_GL \
        >/dev/null 2>&1 </dev/null
fi
unset luxos_gpu_root luxos_gpu_soft luxos_gpu_dev luxos_gpu_id
true
