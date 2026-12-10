# VideoToolbox Compressed Input Buffer Ownership Audit 01

Date: 2026-12-10  
Repository: `q621312/reynard-browser-optimized`  
Pinned Gecko: `33d569888c777e03a147c8318550602589eca55d` (`FIREFOX_161_0_1_RELEASE`)

## Scope and decision

This is a source/API ownership audit of the compressed-input path in `AppleVTDecoder::ProcessDecode()`. It is not a code optimization patch. No Gecko source was changed and no build was run.

**Decision: do not replace the current input-buffer handling with a custom block source or pooled buffer yet.** The available API contract confirms that a non-null memory pointer is used as the CMBlockBuffer backing store; it does not establish when VideoToolbox has finished reading that memory after asynchronous submission. The existing Gecko FIXME says the sample data is copied, but the API-level behavior and the actual copy boundary need to be distinguished before changing ownership.

## 1. Current ownership path

The pinned Gecko implementation follows this sequence:

1. `AppleVTDecoder::Decode()` retains the incoming `MediaRawData` in the task-queue lambda.
2. `ProcessDecode(MediaRawData* aSample)` creates a `CMBlockBuffer` using `aSample->Data()` and `aSample->Size()`.
3. The call passes `kCFAllocatorNull` as the block allocator and no custom block source.
4. `CMSampleBufferCreate()` wraps the block buffer.
5. `VTDecompressionSessionDecodeFrame()` is called with `kVTDecodeFrame_EnableAsynchronousDecompression`.
6. The asynchronous output callback receives a separate `AppleFrameRef`, used for frame metadata and ordering.

The task-queue lambda's captured `RefPtr<MediaRawData>` is guaranteed to live through `ProcessDecode()`. The callback's `AppleFrameRef` is a separate object; it must not be assumed to retain the compressed input bytes unless its definition explicitly does so.

## 2. CoreMedia memory-block contract

Apple documents `CMBlockBufferCreateWithMemoryBlock()` as creating a block buffer backed by a memory block:

- If `memoryBlock` is non-null, that supplied block is used.
- `blockAllocator` controls deallocation of that supplied block.
- Passing `kCFAllocatorNull` means CoreMedia must not deallocate the supplied memory.
- `customBlockSource` is used for allocation/freeing when the API allocates the memory block; it is not a magic retain mechanism for an arbitrary external owner.

Therefore, the call itself should not be described as an unconditional copy of `aSample->Data()`. The Gecko FIXME comment that says the sample data is copied may refer to a later internal copy or to observed behavior elsewhere in the pipeline. That copy boundary is not proven by the call signature alone.

## 3. Asynchronous VideoToolbox boundary

Apple documents that `kVTDecodeFrame_EnableAsynchronousDecompression` allows `VTDecompressionSessionDecodeFrame()` to return before the output callback is called.

The public API documentation consulted here does not specify a precise point at which the caller may release the compressed byte storage backing the supplied `CMSampleBuffer` when asynchronous decompression is enabled. It documents callback timing, but not a separate compressed-input-buffer release callback or an explicit caller-side byte-lifetime guarantee.

This leaves two separate lifetimes to prove:

- the CoreMedia object lifetime (`CMBlockBuffer` / `CMSampleBuffer`);
- the raw byte-storage lifetime (`MediaRawData::Data()`).

Retaining a `CMSampleBufferRef` would preserve the CoreMedia object graph, but it does not by itself retain the external `MediaRawData` allocation passed as `memoryBlock`.

## 4. Why a custom block source is not yet a safe optimization

A custom block source could arrange for a CoreMedia-owned allocation or a holder object to keep an external owner alive, but this is not automatically zero-copy and does not remove ownership complexity.

A correct design would need to account for all paths:

- asynchronous completion callback;
- synchronous frame drop;
- immediate submission error (Apple documents that an error return means no output callback);
- flush and decoder shutdown while frames are pending;
- callback races and duplicate/rejected decode promises;
- callback thread and destruction thread constraints.

A holder that retains `MediaRawData` until callback completion may avoid an early free, but it may also retain many compressed samples concurrently and increase peak memory. A custom allocator that copies the bytes into its own block would simply move the copy rather than eliminate it.

## 5. Required evidence before implementation

Before changing this path, obtain all of the following:

1. Verify the exact `AppleFrameRef` definition in the pinned source and whether it retains any compressed input owner (do not infer this from its name).
2. Establish from the applicable VideoToolbox contract or a controlled instrumented test whether compressed input bytes are consumed/copied before `VTDecompressionSessionDecodeFrame()` returns.
3. If the bytes may be read asynchronously, implement an explicit owner lifetime that releases on every callback/error/drop/flush/shutdown path.
4. Verify callback completion behavior for synchronous drops and errors to avoid leaks or double frees.
5. Measure copy count, CPU time, peak retained compressed bytes, memory pressure, frame latency and dropped frames on iOS 15/16 hardware.
6. Keep the existing path as a fallback until the new lifetime model is proven.

## 6. Findings and status

- `CMBlockBuffer` is backed by the supplied non-null memory pointer: **API contract confirmed**.
- `kCFAllocatorNull` means the external memory is not deallocated by CoreMedia: **API contract confirmed**.
- The `CMBlockBufferCreateWithMemoryBlock()` call itself copies the sample bytes: **not established; do not assume**.
- The Gecko FIXME's claimed copy boundary: **not independently established by the API contract**.
- The exact point at which VideoToolbox stops reading compressed input bytes under asynchronous decode: **not established by the public docs consulted**.
- A safe zero-copy/custom-block-source patch: **not justified yet**.
- Gecko source patch / build / device test / thermal measurement: **none**.

## References

- Apple CoreMedia: `CMBlockBufferCreateWithMemoryBlock` API contract.
- Apple CoreMedia: `CMBlockBufferFlags` and `kCMBlockBufferAlwaysCopyDataFlag`.
- Apple VideoToolbox: `VTDecompressionSessionDecodeFrame` asynchronous callback behavior.
- Pinned Gecko source: `dom/media/platforms/apple/AppleVTDecoder.cpp`, `AppleVTDecoder::Decode()`, `ProcessDecode()`, `CreateAppleFrameRef()`, and `PlatformCallback()`.
