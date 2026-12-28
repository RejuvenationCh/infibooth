// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "InfiBooth",
    platforms: [
        .macOS(.v14),
    ],
    products: [
        .library(name: "InfiBoothCore", targets: ["InfiBoothCore"]),
        .library(name: "InfiBoothApp", targets: ["InfiBoothApp"]),
        .executable(name: "InfiBooth", targets: ["InfiBooth"]),
    ],
    targets: [
        .target(
            name: "InfiBoothCore",
            path: "Sources/InfiBoothCore",
            linkerSettings: [
                .linkedFramework("AVFoundation"),
                .linkedFramework("CoreGraphics"),
                .linkedFramework("CoreImage"),
                .linkedFramework("AppKit"),
            ]
        ),
        .target(
            name: "InfiBoothApp",
            dependencies: ["InfiBoothCore"],
            path: "Sources/InfiBoothApp"
        ),
        .executableTarget(
            name: "InfiBooth",
            dependencies: ["InfiBoothApp"],
            path: "Sources/InfiBoothLauncher"
        ),
        .testTarget(
            name: "InfiBoothCoreTests",
            dependencies: ["InfiBoothCore"],
            path: "Tests/InfiBoothCoreTests"
        ),
        .testTarget(
            name: "InfiBoothAppTests",
            dependencies: ["InfiBoothCore", "InfiBoothApp"],
            path: "Tests/InfiBoothAppTests"
        ),
    ]
)
