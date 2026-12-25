// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "InfiBooth",
    platforms: [
        .macOS(.v14),
    ],
    products: [
        .library(name: "InfiBoothCore", targets: ["InfiBoothCore"]),
        .executable(name: "InfiBooth", targets: ["InfiBoothApp"]),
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
        .executableTarget(
            name: "InfiBoothApp",
            dependencies: ["InfiBoothCore"],
            path: "Sources/InfiBoothApp"
        ),
        .testTarget(
            name: "InfiBoothCoreTests",
            dependencies: ["InfiBoothCore"],
            path: "Tests/InfiBoothCoreTests"
        ),
    ]
)
