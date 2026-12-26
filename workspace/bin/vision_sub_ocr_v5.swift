
import Foundation
import Vision
import ImageIO

let args = CommandLine.arguments
guard args.count >= 3 else { exit(1) }
let folderPath = args[1]
let mode = args[2] // "fast" or "accurate"
let langCsv = args.count >= 4 ? args[3] : "vi-VN,en-US,zh-Hans,zh-Hant,ja-JP,ko-KR"
let recLangs = langCsv.split(separator: ",").map { String($0) }

let fm = FileManager.default
guard let items = try? fm.contentsOfDirectory(atPath: folderPath) else { exit(1) }
let jpgs = items.filter { $0.hasSuffix(".jpg") }.sorted()

struct ObsItem: Codable {
    let midY: Double
    let minX: Double
    let height: Double
    let text: String
}

struct MontageOCR: Codable {
    let file: String
    let items: [ObsItem]
}

var results: [MontageOCR] = []
results.reserveCapacity(jpgs.count)
let isFast = (mode == "fast")

for fname in jpgs {
    autoreleasepool {
        let fullPath = (folderPath as NSString).appendingPathComponent(fname)
        let url = URL(fileURLWithPath: fullPath) as CFURL
        guard let src = CGImageSourceCreateWithURL(url, nil),
              let cgImg = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return }

        let req = VNRecognizeTextRequest()
        req.recognitionLevel = isFast ? .fast : .accurate
        req.usesLanguageCorrection = !isFast
        if !isFast {
            req.recognitionLanguages = recLangs
        }

        let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
        try? handler.perform([req])

        guard let obs = req.results, !obs.isEmpty else { return }
        var itemsOut: [ObsItem] = []
        for o in obs {
            guard let cand = o.topCandidates(1).first else { continue }
            let minConf: Float = isFast ? 0.40 : 0.68
            if cand.confidence < minConf { continue }
            let txt = cand.string.trimmingCharacters(in: .whitespacesAndNewlines)
            if txt.isEmpty { continue }
            itemsOut.append(
                ObsItem(
                    midY: Double(o.boundingBox.midY),
                    minX: Double(o.boundingBox.minX),
                    height: Double(o.boundingBox.height),
                    text: txt
                )
            )
        }
        if !itemsOut.isEmpty {
            results.append(MontageOCR(file: fname, items: itemsOut))
        }
    }
}

let encoder = JSONEncoder()
if let data = try? encoder.encode(results), let str = String(data: data, encoding: .utf8) {
    print(str)
} else {
    print("[]")
}
