// Tests compile the real HWC2 HAL, display, layer and DRM plane code. Only the
// hardware composition planner is fake. No DRM device or Android service opens.
#include <bits/stdc++.h>
#include <drm/drm_fourcc.h>
#define private public
#include "hwc2_device/DrmHwcTwo.h"
#include "drm/DrmPlane.h"
#include "drm/DrmFbImporter.h"
#undef private
// Include the real dispatch source so its file-local getFunction can be tested.
#include "hwc2_device/hwc2_device.cpp"

extern "C" int hw_get_module(const char *, const hw_module_t **) {
    std::fputs("unexpected Android HAL access\n", stderr); std::abort();
}
extern "C" uint64_t atrace_get_enabled_tags() { return 0; }
extern "C" void atrace_begin_body(const char *) { std::abort(); }
extern "C" void atrace_end_body() { std::abort(); }
extern "C" int sync_wait(int, int) {
    std::fputs("unexpected fence wait\n", stderr); std::abort();
}

using namespace android;
struct FakePlanner : CompositorBase {
    void SelectClientLayers(FEComposition &c) override {
        for (auto &item : c.fe_layers) item.second->use_client = true;
    }
    auto PresentComposition(FEComposition &, AtomicCommitArgs &) -> int override {
        std::abort();
    }
    auto Dump() -> std::string override { return "host-only planner"; }
};
struct Fixture {
    DrmDevice drm{nullptr};
    DrmPlane plane{drm, DrmModePlaneUnique{}};
    DrmDisplayPipeline pipeline{};
    Drmhwc2Device device{};
    HwcDisplay *display{};
    Fixture(std::vector<uint32_t> formats = {DRM_FORMAT_XRGB8888, DRM_FORMAT_ARGB8888}) {
        drm.min_resolution_ = {1, 1}; drm.max_resolution_ = {8192, 8192};
        plane.formats_ = std::move(formats);
        plane.bound_pipeline_ = &pipeline;
        pipeline.device = &drm;
        pipeline.primary_plane = std::make_shared<BindingOwner<DrmPlane>>(&plane);
        auto d = std::make_unique<HwcDisplay>(0, HWC2::DisplayType::Physical, &device.drmhwctwo);
        display = d.get();
        display->pipeline_ = &pipeline;
        display->compositor_ = std::make_unique<FakePlanner>();
        device.drmhwctwo.displays_[0] = std::move(d);
    }
    void client_layer() {
        hwc2_layer_t layer{};
        if (display->CreateLayer(&layer) != HWC2::Error::None) std::abort();
        display->get_layer(layer)->SetLayerCompositionType(HWC2_COMPOSITION_CLIENT);
    }
    HWC2::Error validate() {
        uint32_t types = 0, requests = 0;
        return display->ValidateDisplay(&types, &requests);
    }
    auto hook() {
        return reinterpret_cast<HWC2_PFN_GET_CLIENT_TARGET_PROPERTY>(
            HookDevGetFunction(&device, HWC2_FUNCTION_GET_CLIENT_TARGET_PROPERTY));
    }
};
#define CHECK(x) do { if (!(x)) { \
    std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    std::string test = argv[1];
    Fixture f;
    hwc_client_target_property_t prop{-1, -1};
    static_assert(sizeof(prop) == 8, "standard property ABI is two int32 fields");
    if (test == "mandatory_rgba_unknown") {
        CHECK(f.display->GetClientTargetSupport(720,1280,HAL_PIXEL_FORMAT_RGBA_8888,HAL_DATASPACE_UNKNOWN) == HWC2::Error::None);
    } else if (test == "bgra_srgb_support") {
        CHECK(f.display->GetClientTargetSupport(720,1280,HAL_PIXEL_FORMAT_BGRA_8888,HAL_DATASPACE_V0_SRGB) == HWC2::Error::None);
    } else if (test == "invalid_dimensions") {
        CHECK(f.display->GetClientTargetSupport(0,1280,HAL_PIXEL_FORMAT_BGRA_8888,HAL_DATASPACE_UNKNOWN) == HWC2::Error::Unsupported);
    } else if (test == "unsupported_dataspace") {
        CHECK(f.display->GetClientTargetSupport(720,1280,HAL_PIXEL_FORMAT_BGRA_8888,HAL_DATASPACE_BT2020_PQ) == HWC2::Error::Unsupported);
    } else if (test == "no_supported_target" || test == "missing_primary") {
        f.client_layer();
        if (test == "missing_primary") f.pipeline.primary_plane.reset();
        else f.plane.formats_ = {DRM_FORMAT_NV12};
        CHECK(f.validate() == HWC2::Error::NoResources);
        CHECK(!f.display->frame_validated_);
    } else {
        auto get = f.hook();
        CHECK(get != nullptr);
        if (test == "bad_display") {
            CHECK(get(&f.device, 99, &prop) == HWC2_ERROR_BAD_DISPLAY);
        } else if (test == "not_validated") {
            CHECK(get(&f.device, 0, &prop) == HWC2_ERROR_NOT_VALIDATED);
        } else if (test == "no_client") {
            CHECK(f.validate() == HWC2::Error::None);
            CHECK(get(&f.device, 0, &prop) == HWC2_ERROR_NONE);
            CHECK(prop.dataspace == HAL_DATASPACE_UNKNOWN);
        } else if (test == "headless") {
            f.display->pipeline_ = nullptr;
            CHECK(f.validate() == HWC2::Error::None);
            CHECK(get(&f.device, 0, &prop) == HWC2_ERROR_NONE);
            CHECK(prop.dataspace == HAL_DATASPACE_UNKNOWN);
        } else {
            f.client_layer();
            bool rgba = test == "rgba_supported" || test == "both_prefer_rgba";
            if (test == "rgba_supported") f.plane.formats_ = {DRM_FORMAT_ABGR8888};
            if (test == "both_prefer_rgba") f.plane.formats_.push_back(DRM_FORMAT_ABGR8888);
            // Query must not relabel any buffer already handed to HWC.
            f.display->client_output->layer_data.bi = BufferInfo{};
            f.display->client_output->layer_data.bi->format = DRM_FORMAT_ABGR8888;
            auto before_formats = f.plane.formats_;
            auto status = f.validate();
            CHECK(status == HWC2::Error::None || status == HWC2::Error::HasChanges);
            CHECK(get(&f.device, 0, &prop) == HWC2_ERROR_NONE);
            CHECK(prop.pixelFormat == (rgba ? HAL_PIXEL_FORMAT_RGBA_8888 : HAL_PIXEL_FORMAT_BGRA_8888));
            CHECK(prop.dataspace == HAL_DATASPACE_V0_SRGB && prop.dataspace != HAL_DATASPACE_UNKNOWN);
            CHECK(f.display->client_output->layer_data.bi->format == DRM_FORMAT_ABGR8888);
            CHECK(f.plane.formats_ == before_formats);
            CHECK(LegacyBufferInfoGetter::ConvertHalFormatToDrm(prop.pixelFormat) ==
                  (rgba ? DRM_FORMAT_ABGR8888 : DRM_FORMAT_ARGB8888));
            // Revoking validation must also revoke the optional property result.
            f.display->frame_validated_ = false;
            CHECK(get(&f.device, 0, &prop) == HWC2_ERROR_NOT_VALIDATED);
        }
    }
    std::printf("PASS %s\n", test.c_str());
    return 0;
}
