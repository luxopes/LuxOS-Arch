# LuxOS srovnani - Fedora 43 Workstation (stejna sada balicku jako zive ISO: @^workstation-product-environment)
# bez obsluhy: cely disk (vychozi btrfs), uzivatel "bench" s automatickym prihlasenim (GDM), anglictina.
# Navic jen qemu-guest-agent pro mereni.
text
lang en_US.UTF-8
keyboard us
timezone Europe/Prague --utc
network --bootproto=dhcp --hostname=fedora
url --mirrorlist=https://mirrors.fedoraproject.org/mirrorlist?repo=fedora-43&arch=x86_64
repo --name=updates --mirrorlist=https://mirrors.fedoraproject.org/mirrorlist?repo=updates-released-f43&arch=x86_64
ignoredisk --only-use=vda
zerombr
clearpart --all --initlabel --disklabel=gpt
autopart
bootloader --location=mbr
rootpw --lock
user --name=bench --password=bench --plaintext --groups=wheel --gecos="Bench User"
firstboot --disable
# instalace v textovem rezimu by jinak nastavila vychozi cil multi-user (zive ISO startuje graficky)
xconfig --startxonboot
poweroff

%packages
@^workstation-product-environment
qemu-guest-agent
%end

%post
# guest agent smi spoustet prikazy mereni (SELinux zustava zapnuty, jen tento boolean)
setsebool -P virt_qemu_ga_run_unconfined 1
systemctl set-default graphical.target
mkdir -p /etc/gdm
cat > /etc/gdm/custom.conf <<'EOF'
[daemon]
AutomaticLoginEnable=True
AutomaticLogin=bench
EOF
# GNOME uvitani (gnome-initial-setup) by jinak cekalo na kliknuti
mkdir -p /home/bench/.config
echo yes > /home/bench/.config/gnome-initial-setup-done
chown -R bench:bench /home/bench/.config
%end
