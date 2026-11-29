# Bundled Linux library

`libxcb-cursor.so.0` is needed by Qt 6.5 and newer to open windows on X11
(also XWayland), and many Linux systems do not install it (for example a
default Ubuntu 22.04 or Linux Mint 21). `platform_compat.py` loads this copy
before Qt starts.

It must work on the oldest Linux the app supports, so it comes from
**Ubuntu 22.04**: package `libxcb-cursor0` 0.1.1-4ubuntu1 (amd64), source
`xcb-util-cursor`, MIT/X Consortium licence. It needs glibc 2.8 or newer.

The copy that was here before was built on a newer Linux and needed glibc
2.38 (`__isoc23_strtol`), so on Ubuntu 22.04 it could not be loaded, and the
app could not open its window there unless the system had the package.
Check with: `objdump -T libxcb-cursor.so.0.0.0 | grep GLIBC_`
