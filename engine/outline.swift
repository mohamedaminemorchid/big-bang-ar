// The outline of things in a photo, for scan.py. macOS finds what stands out from the background, whatever it is.
//   outline <folder with photos> <out>    <out>/<photo>-<n>.png: white where thing number n is, in the size of the photo
// score.py picks the right thing. Lines that start with "@" are read by it.
import CoreImage
import Foundation
import Vision

func say(_ text: String) { print("@" + text); fflush(stdout) }
let a = CommandLine.arguments
guard a.count == 3 else { say("error wrong use"); exit(1) }
let photos = URL(fileURLWithPath: a[1], isDirectory: true), out = URL(fileURLWithPath: a[2], isDirectory: true), ci = CIContext()
guard #available(macOS 14.0, *) else { say("error old"); exit(1) }
let files = ((try? FileManager.default.contentsOfDirectory(at: photos, includingPropertiesForKeys: nil)) ?? []).filter { $0.pathExtension.lowercased() == "jpg" }.sorted { $0.path < $1.path }
for file in files {
    autoreleasepool {
        let name = file.deletingPathExtension().lastPathComponent
        do {
            let look = VNImageRequestHandler(url: file), ask = VNGenerateForegroundInstanceMaskRequest()
            try look.perform([ask])
            guard let found = ask.results?.first else { say("photo 0 \(name)"); return }
            for n in found.allInstances {
                let mask = CIImage(cvPixelBuffer: try found.generateScaledMaskForImage(forInstances: IndexSet(integer: n), from: look))
                try ci.writePNGRepresentation(of: mask, to: out.appendingPathComponent("\(name)-\(n).png"), format: .L8, colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)
            }
            say("photo \(found.allInstances.count) \(name)")
        } catch { say("failed \(name) \(error.localizedDescription)") }
    }
}
say("done")
