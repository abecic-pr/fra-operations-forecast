set -e
echo APT-SKIP
echo APT-DONE
[ -d windninja ] || git clone -q --depth 1 https://github.com/firelab/windninja.git
cd windninja && git log -1 --format='%H %cd' && mkdir -p build && cd build
cmake .. -DUSE_VCPKG_MANIFEST=OFF -DNINJA_GUI=OFF -DNINJA_CLI=ON -DNINJAFOAM=OFF -DPHONE_HOME_QUERIES=OFF -DWITH_NOMADS_SUPPORT=OFF -DDISABLE_THREDDS_UPDATE=ON -DWITH_LCP_CLIENT=OFF -DENABLE_GMTED=OFF -DBUILD_SURFACE_INPUT_NODATA_FILLER=OFF -DBUILD_TESTING=OFF -DCMAKE_BUILD_TYPE=Release > cmake.log 2>&1 || { tail -40 cmake.log; exit 1; }
echo CMAKE-DONE
make -j4 > make.log 2>&1 || { grep -m20 -B2 -A6 "error" make.log; exit 1; }
echo MAKE-DONE; find . -name "WindNinja_cli" -type f
