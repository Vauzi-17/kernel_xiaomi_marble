# Sourced by the build scripts. Every git fetch from these owners goes to our forks instead, so a build
# still works when an original repository disappears. The pinned commits carry a marble-build-* tag there.
# Set through the environment, so the git settings of the machine stay as they are.
n=${GIT_CONFIG_COUNT:-0}
for owner in AMD178B tgiraud2007 lingqiqi5211 LingLuo17 marble-indonesia; do
  export "GIT_CONFIG_KEY_$n=url.https://github.com/Vauzi-17/.insteadOf" "GIT_CONFIG_VALUE_$n=https://github.com/$owner/"
  n=$((n + 1))
done
export GIT_CONFIG_COUNT=$n
unset n owner
