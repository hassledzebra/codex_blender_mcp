import bpy
from mathutils import Vector


COLLECTION_NAME = "Linear_Actuator"
ROOT_NAME = "Linear_Actuator_Root"


def ensure_collection(name: str):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(collection)
    return collection


def unlink_from_scene_collections(obj):
    for collection in list(obj.users_collection):
        collection.objects.unlink(obj)


def move_to_collection(obj, collection):
    unlink_from_scene_collections(obj)
    if obj.name not in collection.objects:
        collection.objects.link(obj)


def ensure_root(collection, root_name="Linear_Actuator_Root"):
    root = bpy.data.objects.get(root_name)
    if root is None:
        root = bpy.data.objects.new(root_name, None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = 0.35
        collection.objects.link(root)
    else:
        move_to_collection(root, collection)
    root.location = (0.0, 0.0, 0.0)
    return root


def clear_collection_children(collection, keep_names):
    for obj in list(collection.objects):
        if obj.name in keep_names:
            continue
        bpy.data.objects.remove(obj, do_unlink=True)


def clear_existing_actuator_objects():
    for obj in list(bpy.data.objects):
        if obj.name == "Linear_Actuator_Root" or obj.name.startswith("LA_"):
            bpy.data.objects.remove(obj, do_unlink=True)


def add_cylinder(name, radius, depth, location, rotation=(0.0, 1.57079632679, 0.0)):
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=48,
        radius=radius,
        depth=depth,
        location=location,
        rotation=rotation,
    )
    obj = bpy.context.active_object
    obj.name = name
    return obj


def add_cube(name, size, location):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    return obj


def add_material(name, color, metallic=0.0, roughness=0.45):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = color
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def assign_material(obj, mat):
    if not obj.data.materials:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat


def parent_and_collect(obj, root, collection):
    obj.parent = root
    move_to_collection(obj, collection)


globals().update(locals())

clear_existing_actuator_objects()
collection = ensure_collection(COLLECTION_NAME)
root = ensure_root(collection)
clear_collection_children(collection, {"Linear_Actuator_Root"})

paint_dark = add_material("Actuator_Dark", (0.17, 0.18, 0.20, 1.0), metallic=0.1, roughness=0.55)
paint_light = add_material("Actuator_Light", (0.62, 0.66, 0.70, 1.0), metallic=0.05, roughness=0.42)
steel = add_material("Actuator_Steel", (0.72, 0.74, 0.77, 1.0), metallic=0.7, roughness=0.23)
pin_mat = add_material("Actuator_Pin", (0.58, 0.60, 0.63, 1.0), metallic=0.8, roughness=0.22)

# Main dimensions in Blender units.
body_len = 2.40
body_r = 0.20
motor_len = 0.72
motor_r = 0.28
front_head_len = 0.22
front_head_r = 0.24
rod_len = 1.40
rod_r = 0.09
rear_clevis_len = 0.28
front_clevis_len = 0.30
fork_gap = 0.13
fork_thick = 0.045
fork_depth = 0.18
pin_r = 0.025
pin_len = fork_gap + 2 * fork_thick

# Place the assembly so all mating faces touch with zero intended gap.
body_center_x = 0.0
body_front_x = body_center_x + body_len / 2
body_rear_x = body_center_x - body_len / 2
motor_center_x = body_rear_x - motor_len / 2
rear_mount_center_x = motor_center_x - motor_len / 2 - rear_clevis_len / 2
front_head_center_x = body_front_x + front_head_len / 2
rod_center_x = body_front_x + rod_len / 2
front_mount_center_x = body_front_x + rod_len + front_clevis_len / 2

body = add_cylinder("LA_Body", body_r, body_len, (body_center_x, 0.0, 0.0))
motor = add_cylinder("LA_Motor_Can", motor_r, motor_len, (motor_center_x, 0.0, 0.0))
front_head = add_cylinder("LA_Front_Head", front_head_r, front_head_len, (front_head_center_x, 0.0, 0.0))
rod = add_cylinder("LA_Rod", rod_r, rod_len, (rod_center_x, 0.0, 0.0))

assign_material(body, paint_dark)
assign_material(motor, paint_light)
assign_material(front_head, paint_light)
assign_material(rod, steel)

rear_bridge = add_cube(
    "LA_Rear_Clevis_Bridge",
    (rear_clevis_len / 2, fork_thick + fork_gap / 2, fork_depth / 2),
    (rear_mount_center_x, 0.0, 0.0),
)
front_bridge = add_cube(
    "LA_Front_Clevis_Bridge",
    (front_clevis_len / 2, fork_thick + fork_gap / 2, fork_depth / 2),
    (front_mount_center_x, 0.0, 0.0),
)
assign_material(rear_bridge, paint_dark)
assign_material(front_bridge, steel)

for side_sign, suffix in ((1.0, "Top"), (-1.0, "Bottom")):
    rear_fork = add_cube(
        f"LA_Rear_Fork_{suffix}",
        (rear_clevis_len / 2, fork_thick / 2, fork_depth / 2),
        (rear_mount_center_x, side_sign * (fork_gap / 2 + fork_thick / 2), 0.0),
    )
    assign_material(rear_fork, paint_dark)

    front_fork = add_cube(
        f"LA_Front_Fork_{suffix}",
        (front_clevis_len / 2, fork_thick / 2, fork_depth / 2),
        (front_mount_center_x, side_sign * (fork_gap / 2 + fork_thick / 2), 0.0),
    )
    assign_material(front_fork, steel)

rear_pin = add_cylinder(
    "LA_Rear_Pin",
    pin_r,
    pin_len,
    (rear_mount_center_x, 0.0, 0.0),
    rotation=(1.57079632679, 0.0, 0.0),
)
front_pin = add_cylinder(
    "LA_Front_Pin",
    pin_r,
    pin_len,
    (front_mount_center_x, 0.0, 0.0),
    rotation=(1.57079632679, 0.0, 0.0),
)
assign_material(rear_pin, pin_mat)
assign_material(front_pin, pin_mat)

for obj in [obj for obj in bpy.data.objects if obj.name.startswith("LA_")]:
    parent_and_collect(obj, root, collection)

# Keep the default cube out of the way without deleting user content.
cube = bpy.data.objects.get("Cube")
if cube is not None:
    cube.location = Vector((-3.0, 0.0, 0.0))

bpy.context.view_layer.objects.active = root
result = {
    "collection": collection.name,
    "root": root.name,
    "created_objects": sorted(obj.name for obj in collection.objects if obj.name != "Linear_Actuator_Root"),
}
