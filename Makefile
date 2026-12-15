# Thin entry point over the existing cmake workflow. The full gate is CI:
# lint on every PR (.github/workflows/ci.yml) and the build plus functional
# suite on release tags (.github/workflows/build.yml).
BUILD_DIR ?= build

.PHONY: configure build test

# The tree only builds with gcc-14/g++-14; GCC 15/16 fail on src/crypto/sha256.cpp.
configure:
	cmake -B $(BUILD_DIR) -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
		-DCMAKE_C_COMPILER=gcc-14 -DCMAKE_CXX_COMPILER=g++-14

build: configure
	cmake --build $(BUILD_DIR)

# Same invocation as the functional-test job in .github/workflows/build.yml.
# The configured test tree (runner symlink and config.ini) lands in
# $(BUILD_DIR)/test/ during the build.
test: build
	python3 $(BUILD_DIR)/test/functional/test_runner.py --jobs="$$(nproc)" \
		--exclude="wallet_abandonconflict,logos_feature_minerfund_activation,logos_feature_taproot_phaseout"
