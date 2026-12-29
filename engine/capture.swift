// Apple Object Capture, for scan.py. It knows nothing about the object: photos in, camera positions and a 3D model out.
//   capture look <photos> <out> <mask 0|1>                       camera positions (cameras.json), points (points.bin) and the box around them
//   capture make <photos> <out> <mask 0|1> <detail> [6 numbers]  model.usdz, only inside the box if one is given
// scan.py reads the lines that start with "@".
import Foundation
import RealityKit

func say(_ text: String) { print("@" + text); fflush(stdout) }
func stop(_ text: String) -> Never { say("error " + text); exit(1) }

let a = CommandLine.arguments
guard a.count >= 5, ["look", "make"].contains(a[1]) else { stop("wrong use") }
guard PhotogrammetrySession.isSupported else { stop("unsupported") }
let photos = URL(fileURLWithPath: a[2], isDirectory: true), out = URL(fileURLWithPath: a[3], isDirectory: true), mask = a[4] == "1"

var set = PhotogrammetrySession.Configuration()
set.featureSensitivity = .high              // smooth and glossy things have few points
set.sampleOrdering = .unordered
set.isObjectMaskingEnabled = mask
let memory = out.appendingPathComponent(mask ? "memory-object" : "memory-scene", isDirectory: true)   // so "make" does not repeat the work of "look"
try? FileManager.default.createDirectory(at: memory, withIntermediateDirectories: true)
set.checkpointDirectory = memory

var ask: [PhotogrammetrySession.Request] = [.poses, .pointCloud, .bounds]
if a[1] == "make" {
    let kinds: [String: PhotogrammetrySession.Request.Detail] = ["preview": .preview, "reduced": .reduced, "medium": .medium, "full": .full, "raw": .raw]
    guard a.count > 5, let detail = kinds[a[5]] else { stop("wrong detail") }
    var part: PhotogrammetrySession.Request.Geometry? = nil
    if a.count == 12 {
        let b = a[6...11].compactMap { Float($0) }
        guard b.count == 6 else { stop("wrong box") }
        part = .init(bounds: BoundingBox(min: [b[0], b[1], b[2]], max: [b[3], b[4], b[5]]))
    }
    ask = [.modelFile(url: out.appendingPathComponent("model.usdz"), detail: detail, geometry: part)]
}

func write(_ p: PhotogrammetrySession.Poses) throws {
    var list: [[String: Any]] = []
    for (i, c) in p.posesBySample.sorted(by: { $0.key < $1.key }) {
        let q = c.rotation
        list.append(["photo": p.urlsBySample[i]?.lastPathComponent ?? "", "position": [c.translation.x, c.translation.y, c.translation.z].map(Double.init),
                     "rotation_xyzw": [q.imag.x, q.imag.y, q.imag.z, q.real].map(Double.init)])
    }
    try JSONSerialization.data(withJSONObject: list, options: [.prettyPrinted, .sortedKeys]).write(to: out.appendingPathComponent("cameras.json"))
    say("cameras \(list.count)")
}

do {
    let session = try PhotogrammetrySession(input: photos, configuration: set)
    Task {
        var failed = false, last = -1
        do {
            for try await o in session.outputs {
                switch o {
                case .requestProgress(_, let f): if Int(f * 20) != last { last = Int(f * 20); say("progress \(last * 5)") }
                case .requestComplete(_, .poses(let p)): try write(p)
                case .requestComplete(_, .pointCloud(let c)):
                    var d = Data(); for p in c.points { for v in [p.position.x, p.position.y, p.position.z] { withUnsafeBytes(of: v) { d.append(contentsOf: $0) } } }
                    try d.write(to: out.appendingPathComponent("points.bin")); say("points \(c.points.count)")
                case .requestComplete(_, .bounds(let b)): say("box \(b.min.x) \(b.min.y) \(b.min.z) \(b.max.x) \(b.max.y) \(b.max.z)")
                case .requestComplete(_, .modelFile): say("model")
                case .requestError(let q, let e): failed = true; say("failed \(String(describing: q).prefix(9)) \(e)")
                case .invalidSample(let i, let why): say("unreadable \(i) \(why)")
                case .skippedSample(let i): say("skipped \(i)")
                case .automaticDownsampling: say("smaller")          // not enough memory for the full photos
                case .stitchingIncomplete: say("incomplete")         // some photos did not connect to the others
                case .processingComplete: exit(failed ? 1 : 0)
                case .processingCancelled: stop("cancelled")
                default: break
                }
            }
        } catch { stop("\(error)") }
    }
    try session.process(requests: ask)
} catch PhotogrammetrySession.Error.insufficientStorage(let need) { stop("storage \(need)") } catch { stop("\(error)") }
RunLoop.main.run()
