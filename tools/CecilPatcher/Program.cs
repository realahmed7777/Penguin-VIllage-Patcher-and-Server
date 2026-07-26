using System;
using System.IO;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class CecilPatcher
{
    private static TypeDefinition FindType(ModuleDefinition module, string fullName)
    {
        foreach (TypeDefinition type in module.Types)
        {
            TypeDefinition found = FindTypeRecursive(type, fullName);
            if (found != null) return found;
        }
        return null;
    }

    private static TypeDefinition FindTypeRecursive(TypeDefinition type, string fullName)
    {
        if (type.FullName == fullName || type.Name == fullName) return type;
        foreach (TypeDefinition nested in type.NestedTypes)
        {
            TypeDefinition found = FindTypeRecursive(nested, fullName);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodDefinition FindMethod(TypeDefinition type, string name)
    {
        foreach (MethodDefinition method in type.Methods)
            if (method.Name == name) return method;
        return null;
    }

    private static FieldDefinition FindField(TypeDefinition type, string name)
    {
        foreach (FieldDefinition field in type.Fields)
            if (field.Name == name) return field;
        return null;
    }

    private static MethodReference FindExistingMethodReference(ModuleDefinition module,
                                                               string declaringType,
                                                               string methodName,
                                                               string genericArgument)
    {
        foreach (TypeDefinition type in module.Types)
        {
            MethodReference found = FindExistingMethodReferenceRecursive(type, declaringType, methodName, genericArgument);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodReference FindExistingMethodReferenceRecursive(TypeDefinition type,
                                                                        string declaringType,
                                                                        string methodName,
                                                                        string genericArgument)
    {
        foreach (MethodDefinition method in type.Methods)
        {
            if (!method.HasBody) continue;
            foreach (Instruction ins in method.Body.Instructions)
            {
                MethodReference mr = ins.Operand as MethodReference;
                if (mr == null || mr.Name != methodName) continue;
                if (mr.DeclaringType.FullName != declaringType) continue;
                if (genericArgument == null) return mr;

                GenericInstanceMethod gim = mr as GenericInstanceMethod;
                if (gim != null && gim.GenericArguments.Count == 1 &&
                    (gim.GenericArguments[0].FullName == genericArgument ||
                     gim.GenericArguments[0].Name == genericArgument))
                    return mr;
            }
        }

        foreach (TypeDefinition nested in type.NestedTypes)
        {
            MethodReference found = FindExistingMethodReferenceRecursive(nested, declaringType, methodName, genericArgument);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodReference FindOpenUrl(ModuleDefinition module)
    {
        foreach (TypeDefinition type in module.Types)
        {
            MethodReference found = FindOpenUrlRecursive(type);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodReference FindOpenUrlRecursive(TypeDefinition type)
    {
        foreach (MethodDefinition method in type.Methods)
        {
            if (!method.HasBody) continue;
            foreach (Instruction ins in method.Body.Instructions)
            {
                MethodReference mr = ins.Operand as MethodReference;
                if (mr != null && mr.Name == "OpenURL" &&
                    mr.DeclaringType.FullName == "UnityEngine.Application" &&
                    mr.Parameters.Count == 1 &&
                    mr.Parameters[0].ParameterType.FullName == "System.String")
                    return mr;
            }
        }
        foreach (TypeDefinition nested in type.NestedTypes)
        {
            MethodReference found = FindOpenUrlRecursive(nested);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodReference FindMethodReference(ModuleDefinition module,
                                                       string declaringType,
                                                       string methodName,
                                                       int parameterCount)
    {
        foreach (TypeDefinition type in module.Types)
        {
            MethodReference found = FindMethodReferenceRecursive(type, declaringType, methodName, parameterCount);
            if (found != null) return found;
        }
        return null;
    }

    private static MethodReference FindMethodReferenceRecursive(TypeDefinition type,
                                                                string declaringType,
                                                                string methodName,
                                                                int parameterCount)
    {
        foreach (MethodDefinition method in type.Methods)
        {
            if (!method.HasBody) continue;
            foreach (Instruction ins in method.Body.Instructions)
            {
                MethodReference mr = ins.Operand as MethodReference;
                if (mr != null && mr.Name == methodName &&
                    mr.DeclaringType.FullName == declaringType &&
                    mr.Parameters.Count == parameterCount)
                    return mr;
            }
        }
        foreach (TypeDefinition nested in type.NestedTypes)
        {
            MethodReference found = FindMethodReferenceRecursive(nested, declaringType, methodName, parameterCount);
            if (found != null) return found;
        }
        return null;
    }

    public static int Main(string[] args)
    {
        if (args.Length != 4)
        {
            Console.Error.WriteLine("Usage: CecilPatcher INPUT.dll ADMIN_URL BUTTON_TEXT OUTPUT.dll");
            return 2;
        }

        string input = args[0];
        string adminUrl = args[1];
        string buttonText = args[2];
        string output = args[3];

        if (!File.Exists(input))
            throw new FileNotFoundException("Assembly-CSharp.dll was not found", input);

        ReaderParameters rp = new ReaderParameters();
        rp.ReadWrite = false;
        rp.InMemory = true;

        AssemblyDefinition assembly = AssemblyDefinition.ReadAssembly(input, rp);
        ModuleDefinition module = assembly.MainModule;
        TypeDefinition igloo = FindType(module, "IglooDialog");
        TypeDefinition labelType = FindType(module, "UILabel");
        if (igloo == null) throw new InvalidOperationException("IglooDialog type was not found.");
        if (labelType == null) throw new InvalidOperationException("UILabel type was not found.");

        MethodDefinition start = FindMethod(igloo, "Start");
        MethodDefinition clickedVisit = FindMethod(igloo, "ClickedVisit");
        FieldDefinition visitButton = FindField(igloo, "visitButton");
        MethodDefinition setText = FindMethod(labelType, "set_text");
        if (start == null || !start.HasBody) throw new InvalidOperationException("IglooDialog.Start was not found.");
        if (clickedVisit == null || !clickedVisit.HasBody) throw new InvalidOperationException("IglooDialog.ClickedVisit was not found.");
        if (visitButton == null) throw new InvalidOperationException("IglooDialog.visitButton was not found.");
        if (setText == null) throw new InvalidOperationException("UILabel.set_text was not found.");

        MethodReference getLabel = FindExistingMethodReference(module,
            "UnityEngine.GameObject", "GetComponentInChildren", "UILabel");
        bool labelViaTransform = false;
        MethodReference getTransform = null;

        // This older Unity build exposes GetComponentInChildren<T>() through
        // UnityEngine.Component rather than UnityEngine.GameObject. In that case,
        // call it on visitButton.transform.
        if (getLabel == null)
        {
            getLabel = FindExistingMethodReference(module,
                "UnityEngine.Component", "GetComponentInChildren", "UILabel");
            if (getLabel != null)
            {
                getTransform = FindMethodReference(module,
                    "UnityEngine.GameObject", "get_transform", 0);
                if (getTransform == null)
                    throw new InvalidOperationException("GameObject.get_transform() reference was not found.");
                labelViaTransform = true;
            }
        }

        // The URL action is the essential patch. If no compatible label lookup
        // exists, keep the original button text rather than aborting the APK patch.
        bool canRenameButton = getLabel != null;

        MethodReference openUrl = FindOpenUrl(module);
        if (openUrl == null)
            throw new InvalidOperationException("UnityEngine.Application.OpenURL(string) reference was not found.");

        // Rename the existing visit button at runtime when this Unity build
        // exposes a compatible label lookup method.
        if (canRenameButton)
        {
            ILProcessor startIl = start.Body.GetILProcessor();
            Instruction first = start.Body.Instructions[0];
            startIl.InsertBefore(first, startIl.Create(OpCodes.Ldarg_0));
            startIl.InsertBefore(first, startIl.Create(OpCodes.Ldfld, visitButton));
            if (labelViaTransform)
                startIl.InsertBefore(first, startIl.Create(OpCodes.Callvirt, getTransform));
            startIl.InsertBefore(first, startIl.Create(OpCodes.Callvirt, getLabel));
            startIl.InsertBefore(first, startIl.Create(OpCodes.Ldstr, buttonText));
            startIl.InsertBefore(first, startIl.Create(OpCodes.Callvirt, setText));
        }

        // Replace the abandoned visit dialog action with the Android/browser admin page.
        clickedVisit.Body.ExceptionHandlers.Clear();
        clickedVisit.Body.Variables.Clear();
        clickedVisit.Body.Instructions.Clear();
        clickedVisit.Body.InitLocals = false;
        ILProcessor visitIl = clickedVisit.Body.GetILProcessor();
        visitIl.Append(visitIl.Create(OpCodes.Ldstr, adminUrl));
        visitIl.Append(visitIl.Create(OpCodes.Call, openUrl));
        if (openUrl.ReturnType.FullName != "System.Void")
            visitIl.Append(visitIl.Create(OpCodes.Pop));
        visitIl.Append(visitIl.Create(OpCodes.Ret));

        WriterParameters wp = new WriterParameters();
        assembly.Write(output, wp);
        assembly.Dispose();

        if (canRenameButton)
            Console.WriteLine("Patched IglooDialog button text: " + buttonText);
        else
            Console.WriteLine("Warning: button action was patched, but this Unity build did not expose a compatible UILabel lookup; original button text was kept.");
        Console.WriteLine("Patched IglooDialog button URL: " + adminUrl);
        return 0;
    }
}
