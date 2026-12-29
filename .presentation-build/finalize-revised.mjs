import {pathToFileURL} from 'node:url';
const root='C:/Users/App Developer/.codex/plugins/cache/openai-primary-runtime/presentations/26.1221.11919/skills/presentations';
const {finalizePresentation}=await import(pathToFileURL(root+'/container_tools/artifact_tool_utils.mjs').href);
const cwd=process.cwd();
const result=await finalizePresentation({
 workspaceDir:cwd,candidatePath:cwd+'/.presentation-build/revised.pptx',
 finalPath:cwd+'/presentations/Raft_KV_Store_Revised.pptx',
 pythonExecutable:'C:/Users/App Developer/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe',
 integrityValidatorPath:root+'/container_tools/inspect_presentation_package_integrity.py',
 layoutValidatorPath:root+'/container_tools/inspect_presentation_layout_geometry.py',
 explicitTotalSlideCount:9,layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry'],
 fontPolicy:{basis:'design',families:['Arial']},verifyArtifactToolImport:true,
 receiptPath:cwd+'/.presentation-build/revised-validation.json'
});
console.log(result.finalPath);
